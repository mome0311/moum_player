"""The review's data P2 points (B4-B8, B17, B18, A5-A7, A10, A11) and the two notes on the P0/P1 fix (R1, R2)."""
from __future__ import annotations

import dataclasses
import json
import shutil
import sqlite3
from pathlib import Path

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


# ---- B17: writes to the same file never overlap, and each has a temp file of its own -----------------------------
def test_tag_writes_to_one_file_wait_for_each_other(tmp_path, monkeypatch):
    import threading
    import time

    from moum_player.library import tag_writer as tw
    from p2_helpers import make_song

    song = make_song(tmp_path / "a.flac", "Old", "A", "B", value=0.3)
    inside, most, temps = [0], [0], set()
    real = tw._write_file

    def slow(tmp, *a, **k):
        inside[0] += 1
        most[0] = max(most[0], inside[0])
        temps.add(str(tmp))
        time.sleep(0.05)
        try:
            return real(tmp, *a, **k)
        finally:
            inside[0] -= 1
    monkeypatch.setattr(tw, "_write_file", slow)
    ths = [threading.Thread(target=tw.write_tags, args=(song, {"title": f"T{i}"})) for i in range(4)]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    assert most[0] == 1 and len(temps) == 4
    assert tw.read_tags(song)["title"] in {f"T{i}" for i in range(4)}
    assert not list(tmp_path.glob(".*moum-tmp*"))


# ---- B18: settings are flushed to disk, and a file that cannot be read is kept aside ----------------------------
def test_unreadable_settings_are_kept_aside(tmp_path):
    from moum_player.settings import Settings

    p = tmp_path / "settings.json"
    p.write_text('{"volume": 0.5, "deck_db_path": "D:/deck', encoding="utf-8")      # cut short
    s = Settings(p)
    assert s.get("volume") == Settings(tmp_path / "none.json").get("volume")
    assert s.save()
    aside = list(tmp_path.glob("settings.json.broken-*"))
    assert len(aside) == 1 and "D:/deck" in aside[0].read_text(encoding="utf-8")
    assert Settings(p).save() and len(list(tmp_path.glob("settings.json.broken-*"))) == 1   # only once
    assert not list(tmp_path.glob("*.tmp"))


# ---- R1: a tag write that begins while a song is being opened still gets the file ---------------------------------
def _opening_then_held(monkeypatch, e, path):
    from moum_player.audio import engine as eng

    real, opened = eng.TrackStream, []

    def opening(p, *a, **k):
        s = real(p, *a, **k)
        opened.append(s)
        if str(p) == str(path):
            e.hold_file(str(p))                  # the write starts between the open and the hand-over
        return s
    monkeypatch.setattr(eng, "TrackStream", opening)
    return opened


def test_prefetch_that_opened_during_a_tag_write_is_not_kept(tmp_path, monkeypatch):
    from test_engine import consts, make_engine, run

    a, b = consts(tmp_path, (8000 * 2, 0.25), (8000 * 2, 0.5))
    e = make_engine(prefetch_sec=10.0)
    e.set_queue([a, b], 0)
    opened = _opening_then_held(monkeypatch, e, b.path)
    run(e, 2, block=500)
    late = [s for s in opened if str(s.path) == str(b.path)]
    assert late and all(s._closed for s in late) and e._next is None
    monkeypatch.undo()
    e.release_file(b.path)
    e.service()
    assert e._next is not None and e._next[1] is not None


def test_song_started_during_a_tag_write_waits_for_it(tmp_path, monkeypatch):
    from moum_player.audio.engine import PLAYING
    from test_engine import consts, make_engine

    a, b = consts(tmp_path, (8000 * 2, 0.25), (8000 * 2, 0.5))
    e = make_engine()
    opened = _opening_then_held(monkeypatch, e, b.path)
    e.set_queue([a, b], 1)                              # the person double-clicks the song being written
    assert e._cur is None and all(s._closed for s in opened) and e.state == PLAYING
    monkeypatch.undo()
    e.release_file(b.path)
    e.service()
    assert e._cur is not None and str(e._cur.path) == str(b.path)


# ---- B4: a song moved in the player keeps its place on the drive -----------------------------------------------------

def _moved(ts, new_src):
    t = ts[0]
    Path(new_src).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(t.src, new_src)
    return [dataclasses.replace(t, src=str(new_src))] + ts[1:]


@pytest.mark.parametrize("mode", ["add", "mirror"])
def test_moved_song_keeps_its_file_on_the_drive(lib, tmp_path, mode):
    from moum_player.library import export_deck_usb as usb
    ts, ex, pls = _export(lib)
    drive = tmp_path / "drive"
    drive.mkdir()
    usb.run(usb.plan(ts, drive, "deck", mode), pls, ex, usb.Options())
    first = usb.plan(ts, drive, "deck", mode).items[0].rel
    ts2 = _moved(ts, tmp_path / "Organised" / "One.flac")
    p = usb.plan(ts2, drive, "deck", mode)
    assert p.items[0].rel == first and "(2)" not in p.items[0].rel
    assert p.removed == []
    usb.run(p, pls, ex, usb.Options())
    music = sorted(x.name for x in (drive).rglob("*.flac"))
    assert len(music) == 3 and not any("(2)" in m for m in music)
    side = json.loads((drive / usb.STORE_DIR / usb.SIDECAR).read_text(encoding="utf-8"))
    assert sorted(side["files"].values()) == sorted(set(side["files"].values()))   # one owner per place
    assert usb.plan(ts2, drive, "deck", mode).items[0].status == usb.UNCHANGED


def test_a_different_file_with_the_same_id_is_not_taken_for_the_old_one(lib, tmp_path):
    from moum_player.library import export_deck_usb as usb
    ts, ex, pls = _export(lib)
    drive = tmp_path / "drive"
    drive.mkdir()
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    new = tmp_path / "Other" / "One.flac"
    ts2 = _moved(ts, new)
    with open(new, "ab") as f:
        f.write(b"\0" * 10)                          # not the same size: not the same file
    p = usb.plan(ts2, drive, "deck", "add")
    assert p.rekeyed == {}


# ---- B5: the drive's record is written in one step and survives a cut ---------------------------------------------

def test_sidecar_written_atomically_with_a_backup(lib, tmp_path):
    from moum_player.library import export_deck_usb as usb
    ts, ex, pls = _export(lib)
    drive = tmp_path / "drive"
    drive.mkdir()
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    d = drive / usb.STORE_DIR
    assert (d / (usb.SIDECAR + ".bak")).is_file() and not (d / (usb.SIDECAR + ".tmp")).exists()
    (d / usb.SIDECAR).write_text('{"files": {"x', encoding="utf-8")        # cut short
    p = usb.plan(ts, drive, "deck", "add")
    assert [i.status for i in p.items] == [usb.UNCHANGED] * 3
    assert not any("(2)" in i.rel for i in p.items)


# ---- A5: a rescan does not bring back songs removed or moved while it ran ---------------------------------------------

def test_rescan_results_update_only_songs_still_in_place(tmp_path):
    from moum_player.library.player_db import LibRow, PlayerDB
    db = PlayerDB(tmp_path / "player.db")
    a, b, c = (LibRow(path=str(tmp_path / f"{n}.flac"), title=n, bpm=120.0 if n == "a" else None) for n in "abc")
    db.add_library([a, b, c])
    snapshot = [dataclasses.replace(r) for r in db.library_rows()]       # what the rescan started from
    # while it ran: b was removed, c was moved by Organise
    db.conn.execute("DELETE FROM library WHERE id=?", (b.id,))
    db.relocate([(c.path, str(tmp_path / "moved" / "c.flac"))])
    for r in snapshot:
        r.title, r.missing, r.bpm = r.title.upper(), True, 99.0
    assert db.update_library(snapshot) == 1
    rows = {r.path: r for r in db.library_rows()}
    assert sorted(rows) == sorted([a.path, str(tmp_path / "moved" / "c.flac")])   # b not back, no ghost of c
    assert rows[a.path].title == "A" and rows[a.path].missing and rows[a.path].bpm == 120.0   # BPM kept
    assert rows[str(tmp_path / "moved" / "c.flac")].title == "c"
    db.close()


# ---- A6: when player.db cannot follow an Organise, the files and player.db still agree --------------------------------

class _FakePDB:
    def __init__(self, fail):
        self.fail, self.calls = list(fail), []

    def relocate(self, moves):
        from moum_player.library.player_db import PlayerDBError
        self.calls.append(list(moves))
        if self.fail and self.fail.pop(0):
            raise PlayerDBError("disk full")
        return len(moves)

    def load_overrides(self):
        return {}


def _fake_win(pdb):
    from types import SimpleNamespace
    toasts, actions = [], []
    relink = SimpleNamespace(announce_move=lambda done, text, ms, acts, dot, kind: actions.extend(acts) or
                             toasts.append(text), after_move=lambda moves: None)
    win = SimpleNamespace(pdb=pdb, show_toast=lambda text, *a, **k: toasts.append(str(text)), deck_relink=relink,
                          engine=SimpleNamespace(queue=SimpleNamespace(items=[])), _own_changed=lambda: None)
    return win, toasts, actions


def _two_moved(tmp_path):
    root = tmp_path / "lib"
    pairs = []
    for n in ("a", "b"):
        src, dst = root / "old" / f"{n}.flac", root / "new" / f"{n}.flac"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(n.encode())
        pairs.append((str(src), str(dst)))
    (root / "old").mkdir()
    return root, pairs


def test_organise_rollback_records_files_that_could_not_go_back(tmp_path):
    from moum_player.ui import tidy
    root, done = _two_moved(tmp_path)
    Path(done[1][0]).write_bytes(b"someone else")       # b's old place is taken: b cannot go back
    win, toasts, _ = _fake_win(_FakePDB([True, False]))
    assert tidy._finish_moves(win, done, [], str(root)) == 0
    assert Path(done[0][0]).read_bytes() == b"a" and Path(done[1][1]).read_bytes() == b"b"
    assert win.pdb.calls[-1] == [done[1]]               # player.db follows b to its new place
    assert "1 file could not be moved back" in toasts[-1]


def test_organise_undo_puts_files_back_when_player_db_fails(tmp_path):
    from moum_player.ui import tidy
    root, done = _two_moved(tmp_path)
    win, toasts, actions = _fake_win(_FakePDB([False, True]))
    tidy._finish_moves(win, done, [], str(root))
    undo = next(a[1] for a in actions if a[0] == "Undo")
    undo()
    assert all(Path(dst).is_file() and not Path(src).exists() for src, dst in done)   # same as player.db
    assert "left where they were" in toasts[-1]


# ---- A7: embedding a cover never loses the file's own picture ------------------------------------------------------

def _png(color=(255, 0, 0)):
    import struct
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"\x00" + bytes(color)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_cover_embed_skips_unreadable_files_and_is_in_the_undo_log(tmp_path, monkeypatch):
    from moum_player.library import tag_writer as tw
    from moum_player.ui import online_tools
    from p2_helpers import make_song
    a = make_song(tmp_path / "a.flac", "A", "X", "Al", track=1)
    b = make_song(tmp_path / "b.flac", "B", "X", "Al", track=2)
    tw.write_tags(b, {}, cover=_png((0, 0, 255)))               # b has its own picture
    real = tw.read_cover

    def flaky(p):                                               # b's picture cannot be read just now
        if str(p) == str(b):
            raise tw.TagWriteError("locked")
        return real(p)

    monkeypatch.setattr(tw, "read_cover", flaky)
    log = tmp_path / "tag_writes.jsonl"
    done, stopped = online_tools._embed_all([(str(a), _png()), (str(b), _png())], log=log)
    assert [p for p, _old in done] == [str(a)] and not stopped and done[0][1] is None
    assert real(b) == _png((0, 0, 255))                         # b untouched, so its Undo cannot remove it
    batches = tw.list_batches(log)
    assert len(batches) == 1                                    # Edit > Undo tag writes… can take it back
    tw.restore_batch(log, batches[0])
    assert real(a) is None


# ---- notes on the security fix (R1-R4 of review-fix-review-security) ------------------------------------------------

def test_toast_tooltip_is_never_html(qtbot):
    from PySide6.QtWidgets import QWidget

    from moum_player.ui.widgets import Toast
    host = QWidget()
    qtbot.addWidget(host)
    t = Toast(host)
    t.show_message("<b>Bold</b> title")
    assert t.toolTip() != "<b>Bold</b> title" and "&lt;b&gt;" in t.toolTip()


def test_unknown_trigger_says_when_this_pcs_deck_could_not_be_read(tmp_path):
    from moum_player.library import export_deck_usb as usb
    from moum_player.library.export_common import DeckExtras
    db = usb.store_path(tmp_path)
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE t (a); CREATE TRIGGER x AFTER INSERT ON t BEGIN SELECT 1; END;")
    c.close()
    with pytest.raises(usb.UnknownTrigger) as e:
        usb.check_store(tmp_path, DeckExtras())
    assert e.value.no_schema


def test_ffmpeg_mirror_rate_limit_has_a_clear_message(tmp_path, monkeypatch):
    import urllib.error

    from moum_player import ffmpeg_setup as fs

    def fake(url, dest, progress, cancel, limit=None):
        if url == fs.MIRROR_URL:
            raise fs.InstallError("could not download ffmpeg: 403") from urllib.error.HTTPError(url, 403, "", {}, None)
        Path(dest).write_text("0" * 64)

    monkeypatch.setattr(fs, "_download", fake)
    monkeypatch.setattr(fs, "can_install", lambda: True)
    with pytest.raises(fs.InstallError, match="too many requests"):
        fs.install()


# ---- A10: closing waits for a task that changes files, so its result is stored ----------------------------------

def test_closing_waits_for_a_slow_overlay_task_and_stores_its_result(qtbot, tmp_path, deck_db_path):
    import threading
    import time

    from moum_player.ui.bg_job import run_in_overlay
    from synth import make_deck_db
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.SHUTDOWN_WAIT = 20.0
    stored = []
    started = threading.Event()

    def work(step, cancelled):                    # a slow move: stops only after the current file (7 s > old 5 s)
        started.set()
        time.sleep(6)
        return "moved one file"

    run_in_overlay(win, "Move", "Moving…", work, lambda r, c: stored.append(r))
    assert started.wait(5)
    win._quitting = True
    win.close()
    assert stored == ["moved one file"]


# ---- A11: files copied after the library could not be saved are listed, not forgotten ---------------------------

def test_import_lists_copied_files_that_were_not_saved():
    import threading
    from types import SimpleNamespace

    from moum_player.library.player_db import LibRow, PlayerDBError
    from moum_player.ui.import_panel import ImportPanel

    def store(rows, fixes):
        raise PlayerDBError("disk full")

    me = SimpleNamespace(store_error="", unsaved=[], _cancel=threading.Event(),
                         win=SimpleNamespace(store_import_rows=store))
    ImportPanel._on_batch(me, [LibRow(path="D:/Music/A/1.flac", mode="copy")], {})
    ImportPanel._on_batch(me, [LibRow(path="D:/Music/A/2.flac", mode="copy"), LibRow(path="E:/x.flac", mode="link")], {})
    assert me.store_error == "disk full" and me._cancel.is_set()
    assert me.unsaved == ["D:/Music/A/1.flac", "D:/Music/A/2.flac"]
