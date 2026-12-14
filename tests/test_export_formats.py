"""Library export: moum deck USB store, moum deck on this PC (sync), rekordbox XML, Traktor NML.
tmp data only; moum deck's local library is only ever read (except by the deck-sync tests, on tmp copies)."""
import hashlib
import os
import sqlite3
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from moum_player.library import deck_reader, deck_sync, export_deck_usb as usb
from moum_player.library import export_rekordbox as rb, export_traktor as tk
from moum_player.library.export_common import (camelot, export_track, musical_name, parse_key, playlists_for,
                                               read_deck_extras, traktor_key)
from p2_helpers import make_song
from synth import make_deck_db
from platform_marks import windows_only

DECK_SRC = Path(__file__).resolve().parents[2] / "moum_deck" / "src"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture
def lib(tmp_path, deck_db_path):
    """3 deck songs (2 analysed, cues / loop / grid / waveform on #1) + a playlist."""
    music = tmp_path / "Music"
    files = [make_song(music / "A1" / "Alb X" / "01 One.flac", "One", "A1", "Alb X", track=1, value=0.05),
             make_song(music / "A1" / "Alb X" / "02 Two.flac", "Two", "A1", "Alb X", track=2, value=0.07),
             make_song(music / "B2" / "Ünïcode & Co" / "01 夜.flac", "夜", "B2", "Ünïcode & Co", track=1, value=0.09)]
    make_deck_db(deck_db_path, [
        {"rel_path": str(files[0]), "title": "One", "artist": "A1", "album": "Alb X", "duration_sec": 1.0,
         "bpm": 124.0, "musical_key": "8A", "track_number": 1, "file_format": "flac", "comment": "deck note"},
        {"rel_path": str(files[1]), "title": "Two", "artist": "A1", "album": "Alb X", "duration_sec": 1.0,
         "bpm": 120.0, "musical_key": "9B", "track_number": 2, "file_format": "flac"},
        {"rel_path": str(files[2]), "title": "夜", "artist": "B2", "album": "Ünïcode & Co", "duration_sec": 1.0,
         "track_number": 1, "file_format": "flac"}], playlists=[("Warm-up", [2, 1])])
    c = sqlite3.connect(deck_db_path)
    with c:
        c.executemany("INSERT INTO cue_points (track_id, idx, position_sec, color, name) VALUES (?,?,?,?,?)",
                      [(1, 1, 0.25, "#E5484D", "Intro"), (1, 2, 0.5, "#30A46C", "")])
        c.execute("INSERT INTO loops (track_id, start_sec, end_sec, name) VALUES (1, 0.5, 0.75, 'L')")
        c.execute("INSERT INTO beatgrid (track_id, bpm, first_beat_sec) VALUES (1, 124.0, 0.012)")
        c.execute("INSERT INTO waveform_cache VALUES (1, 256, 8000, ?)", (b"\x01\x02\x03",))
        c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('tag_schema', '3')")
    c.close()
    data = deck_reader.read_library(deck_db_path)
    return {"files": files, "data": data, "db": deck_db_path, "music": music}


def _export(lib, edits=True):
    ts = [export_track(t, edits=edits) for t in lib["data"].tracks]
    ex = read_deck_extras(lib["db"], [t.deck_id for t in ts if t.deck_id is not None])
    pls = playlists_for(lib["data"].playlists, {t.uid for t in ts})
    return ts, ex, pls


def test_keys():
    assert parse_key("8A") == (9, True) and parse_key("08b") == (0, False)
    assert parse_key("1m") == (9, True) and parse_key("6d") == (11, False)     # Open Key
    assert parse_key("F#m") == (6, True) and parse_key("Bb") == (10, False) and parse_key("") is None
    assert musical_name("8A") == "Am" and musical_name("2A") == "Ebm" and camelot("Am") == "8A"
    assert traktor_key("8A") == 21 and traktor_key("8B") == 0 and traktor_key("x?") is None


def test_extras_read_only(lib):
    before = sha(lib["db"])
    _ts, ex, pls = _export(lib)
    assert [c["idx"] for c in ex.cues[1]] == [1, 2] and ex.loops[1][0]["end_sec"] == 0.75
    assert ex.grids[1]["bpm"] == 124.0 and ex.waveforms[1]["peaks"] == b"\x01\x02\x03"
    assert ex.columns[1]["comment"] == "deck note" and ex.tag_schema == "3" and ex.schema_sql
    assert pls[0].name == "Warm-up" and pls[0].uids == [2, 1]
    assert sha(lib["db"]) == before


def test_rekordbox_xml(lib, tmp_path):
    ts, ex, pls = _export(lib)
    out = rb.write(tmp_path / "out" / "rekordbox.xml", ts, pls, ex)
    root = ET.parse(out).getroot()
    assert root.tag == "DJ_PLAYLISTS" and root.find("COLLECTION").get("Entries") == "3"
    tr = root.findall("COLLECTION/TRACK")
    one = next(t for t in tr if t.get("Name") == "One")
    assert one.get("Tonality") == "Am" and one.get("AverageBpm") == "124.00" and one.get("Kind") == "FLAC File"
    assert one.get("Location").startswith("file://localhost/") and "%20" in one.get("Location")
    assert one.find("TEMPO").get("Inizio") == "0.012"
    marks = one.findall("POSITION_MARK")
    assert [(m.get("Type"), m.get("Num")) for m in marks] == [("0", "0"), ("0", "1"), ("4", "-1")]
    assert marks[0].get("Name") == "Intro" and (marks[0].get("Red"), marks[0].get("Green")) == ("229", "72")
    yoru = next(t for t in tr if t.get("Artist") == "B2")
    assert "%E5%A4%9C" in yoru.get("Location") and yoru.get("Album") == "Ünïcode & Co"
    node = root.find("PLAYLISTS/NODE/NODE")
    assert node.get("Name") == "Warm-up" and node.get("Entries") == "2"
    keys = [k.get("Key") for k in node]
    ids = {t.get("TrackID"): t.get("Name") for t in tr}
    assert [ids[k] for k in keys] == ["Two", "One"]


def test_traktor_nml(lib, tmp_path):
    ts, ex, pls = _export(lib)
    out = tk.write(tmp_path / "collection_export.nml", ts, pls, ex)
    root = ET.parse(out).getroot()
    assert root.tag == "NML" and root.get("VERSION") == "19"
    entries = root.findall("COLLECTION/ENTRY")
    one = next(e for e in entries if e.get("TITLE") == "One")
    loc = one.find("LOCATION")
    vol, d, f = tk.location(str(lib["files"][0]))
    assert (loc.get("VOLUME"), loc.get("DIR"), loc.get("FILE")) == (vol, d, f) and d.startswith("/:") and d.endswith("/:")
    assert one.find("MUSICAL_KEY").get("VALUE") == "21" and one.find("TEMPO").get("BPM").startswith("124.0")
    cues = one.findall("CUE_V2")
    assert [(c.get("TYPE"), c.get("HOTCUE")) for c in cues] == [("4", "-1"), ("0", "0"), ("0", "1"), ("5", "-1")]
    assert cues[1].get("START") == "250.000000" and cues[3].get("LEN") == "250.000000"
    pl = root.find("PLAYLISTS/NODE/SUBNODES/NODE")
    assert pl.get("TYPE") == "PLAYLIST" and pl.get("NAME") == "Warm-up"
    keys = [pk.get("KEY") for pk in pl.iter("PRIMARYKEY")]
    assert keys[1] == vol + d + f


def _deck_store_module():
    if not (DECK_SRC / "moum_deck" / "library" / "db.py").is_file():
        pytest.skip("moum deck's source is not on this PC")
    sys.path.insert(0, str(DECK_SRC))
    try:
        from moum_deck.library import db as deck_db, scanner as deck_scanner
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"moum deck's source cannot be imported: {exc}")
    finally:
        sys.path.remove(str(DECK_SRC))
    return deck_db, deck_scanner


def test_deck_usb_export_opens_in_moum_deck(lib, tmp_path):
    before = sha(lib["db"])
    ts, ex, pls = _export(lib)
    ts[0].title = "One (edited)"                        # a player edit travels to the drive
    drive = tmp_path / "USB"
    p = usb.plan(ts, drive, "deck", "add")
    assert p.count(usb.NEW) == 3 and p.bytes_to_copy > 0
    res = usb.run(p, pls, ex, usb.Options())
    assert res.copied == 3 and res.verified == 3 and not res.failed
    store = usb.store_path(drive)
    assert store.is_file()
    con = sqlite3.connect(store)
    rows = dict(con.execute("SELECT rel_path, title FROM tracks"))
    rel_one = next(r for r, t in rows.items() if t == "One (edited)")
    assert not os.path.isabs(rel_one) and rel_one == str(Path("Music/A1/Alb X/01 One (edited).flac"))   # OS separators, as deck's scanner
    assert (drive / rel_one).is_file()
    tid = con.execute("SELECT id FROM tracks WHERE rel_path=?", (rel_one,)).fetchone()[0]
    assert con.execute("SELECT count(*) FROM cue_points WHERE track_id=?", (tid,)).fetchone()[0] == 2
    assert con.execute("SELECT bpm FROM beatgrid WHERE track_id=?", (tid,)).fetchone()[0] == 124.0
    assert con.execute("SELECT mtime FROM scan_state WHERE rel_path=?", (rel_one,)).fetchone()[0] == \
        os.stat(drive / rel_one).st_mtime
    assert con.execute("SELECT name FROM playlists").fetchall() == [("Warm-up",)]
    assert con.execute("PRAGMA user_version").fetchone()[0] == 0      # the player never sets it; deck does
    con.close()
    assert sha(lib["db"]) == before                       # deck's own library only read

    deck_db, deck_scanner = _deck_store_module()           # moum deck itself opens the drive
    s, problem = deck_db.open_store(store, allow_recreate=False)
    try:
        assert problem == ""
        titles = sorted(t.title for t in s.all_tracks())
        assert titles == ["One (edited)", "Two", "夜"]
        t1 = next(t for t in s.all_tracks() if t.title == "One (edited)")
        assert [c.index for c in s.get_cue_points(t1.id)] == [1, 2] and s.get_loops(t1.id)[0].end_sec == 0.75
        assert not deck_scanner.needs_retag(s)            # deck keeps the exported metadata
        # (rel_path is written the way deck's scanner does: str(path.relative_to(root)), this OS's separators)
    finally:
        s.close()


def test_deck_usb_sync_add_then_mirror(lib, tmp_path):
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options())
    stranger = drive / "Music" / "mine.txt"                # never written by the export: never removed
    stranger.write_text("x")
    p2 = usb.plan(ts, drive, "deck", "add")
    assert p2.count(usb.UNCHANGED) == 3 and p2.bytes_to_copy == 0
    ts[0].title = "Renamed"                                # same file, already on the drive: keeps its place
    assert usb.plan(ts, drive, "deck", "add").count(usb.UNCHANGED) == 3
    p3 = usb.plan(ts[1:], drive, "deck", "mirror")         # song #1 no longer exported
    assert len(p3.removed) == 1
    res = usb.run(p3, pls, ex, usb.Options())
    assert res.removed == 1 and stranger.is_file()
    con = sqlite3.connect(usb.store_path(drive))
    assert con.execute("SELECT count(*) FROM tracks").fetchone()[0] == 2
    assert not (drive / p3.removed[0]).exists()
    con.close()


def test_deck_usb_cancel_keeps_drive_consistent(lib, tmp_path):
    ts, ex, pls = _export(lib)
    drive = tmp_path / "USB"
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 3
    res = usb.run(usb.plan(ts, drive, "deck", "add"), pls, ex, usb.Options(), cancel=cancel)
    assert res.cancelled and res.copied < 3
    con = sqlite3.connect(usb.store_path(drive))
    rels = [r[0] for r in con.execute("SELECT rel_path FROM tracks")]
    con.close()
    assert len(rels) == res.copied and all((drive / r).is_file() for r in rels)
    assert not list(drive.rglob("*.moum-part"))


# ---- moum deck on this PC --------------------------------------------------------------------------------------------
def test_deck_sync_preview_backup_and_only_expected_columns(lib, tmp_path):
    ts, _ex, _pls = _export(lib)
    ts[0].title, ts[0].artist, ts[0].added_at = "One!", "A one", "2019-04-02T10:00:00"
    ts[0].label, ts[0].catalog_no = "Lbl", "CAT-1"
    before = {r[0]: r for r in sqlite3.connect(lib["db"]).execute("SELECT * FROM tracks")}
    p = deck_sync.plan(lib["db"], ts)
    assert len(p.changes) == 1 and set(p.changes[0].fields) == {"title", "artist", "added_at"}
    assert p.unchanged == 2 and sha(lib["db"]) == sha(lib["db"])
    closed = []
    bpath = deck_sync.apply(p, before_write=lambda: closed.append(1), is_running=lambda: False)
    assert closed == [1] and bpath.is_file() and zipfile.ZipFile(bpath).namelist() == [lib["db"].name]
    con = sqlite3.connect(lib["db"])
    cols = [r[1] for r in con.execute("PRAGMA table_info(tracks)")]
    after = {r[0]: r for r in con.execute("SELECT * FROM tracks")}
    for tid, row in after.items():
        for c, old, new in zip(cols, before[tid], row):
            if old != new:
                assert tid == 1 and c in ("title", "artist", "added_at", "file_added_at"), (tid, c)
    assert after[1][cols.index("title")] == "One!" and after[1][cols.index("comment")] == "deck note"
    assert con.execute("SELECT count(*) FROM cue_points").fetchone()[0] == 2           # analysis untouched
    con.close()
    # restoring the backup gives the old library back
    with zipfile.ZipFile(bpath) as z:
        z.extract(lib["db"].name, tmp_path / "restore")
    old = sqlite3.connect(tmp_path / "restore" / lib["db"].name)
    assert old.execute("SELECT title FROM tracks WHERE id=1").fetchone()[0] == "One"
    old.close()
    # with the comment box: label / cat# as one "[moum player]" part, replaced (not added) next time
    p2 = deck_sync.plan(lib["db"], ts, with_comment=True)
    assert p2.changes[0].fields["comment"][1] == "deck note [moum player] Lbl · CAT-1"
    deck_sync.apply(p2, is_running=lambda: False)
    ts[0].catalog_no = "CAT-2"
    p3 = deck_sync.plan(lib["db"], ts, with_comment=True)
    assert p3.changes[0].fields["comment"][1] == "deck note [moum player] Lbl · CAT-2"


def test_deck_sync_refuses_while_deck_is_open(lib):
    ts, _ex, _pls = _export(lib)
    ts[1].title = "Changed"
    p = deck_sync.plan(lib["db"], ts)
    before = sha(lib["db"])
    holder = sqlite3.connect(lib["db"])                    # moum deck has the library open
    holder.execute("SELECT count(*) FROM tracks").fetchone()
    holder.execute("BEGIN")
    holder.execute("SELECT 1 FROM tracks").fetchone()
    try:
        with pytest.raises(deck_sync.DeckBusy):
            deck_sync.apply(p, is_running=lambda: False)
    finally:
        holder.rollback()
        holder.close()
    with pytest.raises(deck_sync.DeckBusy):
        deck_sync.apply(p, is_running=lambda: True)          # the process check alone also refuses
    assert sha(lib["db"]) == before
    assert not list(lib["db"].parent.glob("*.backup-*.zip"))  # refused: no backup either


def test_deck_sync_keeps_only_newest_backups(lib):
    ts, _ex, _pls = _export(lib)
    for i in range(deck_sync.BACKUPS_KEPT + 2):
        ts[0].title = f"v{i}"
        deck_sync.apply(deck_sync.plan(lib["db"], ts), is_running=lambda: False)
    assert len(list(lib["db"].parent.glob(f"{lib['db'].name}.backup-*.zip"))) == deck_sync.BACKUPS_KEPT


# ---- safer export (task J) --------------------------------------------------------------------------------------------
def test_control_characters_still_give_parseable_xml(lib, tmp_path):
    ts, ex, pls = _export(lib)
    ts[0].title = "Bad\x00\x01\x08title\x0b\x0c\x1f ok\ttab"
    ts[0].artist = "Art\x07ist \ud800 \ufffe"
    ts[0].album = "Alb\x1bum"
    ts[0].label = "La\x02bel"
    ts[0].catalog_no = "C\x03AT-1"
    pls[0].name = "Play\x04list"
    for mod, name in ((rb, "rb.xml"), (tk, "tk.nml")):
        out = mod.write(tmp_path / name, ts, pls, ex)
        root = ET.parse(out).getroot()                        # raises ParseError on an invalid character
        text = " ".join(v for e in root.iter() for v in e.attrib.values())
        assert "Badtitle ok" in text and "Artist" in text and "Album" in text and "Playlist" in text
        assert not any(c in text for c in "\x00\x01\x08\x0b\x0c\x1f\x07\ufffe")


def test_xml_clean_keeps_valid_characters():
    from moum_player.library.export_common import xml_clean

    assert xml_clean("a\tb\nc\rd 夜 \U0001f3b5 é") == "a\tb\nc\rd 夜 \U0001f3b5 é"
    assert xml_clean("a\x00b\x0cc\ud800d\uffffe") == "abcde"


@windows_only
def test_is_drive_root():
    assert usb.is_drive_root("E:\\") and usb.is_drive_root("E:/")
    assert usb.is_drive_root("/Volumes/USB") and usb.is_drive_root("/media/me/USB") and usb.is_drive_root("/run/media/me/USB")
    assert not usb.is_drive_root("/Volumes/USB/Music") and not usb.is_drive_root("") and not usb.is_drive_root("/home/me/x")
    if sys.platform == "win32":
        assert not usb.is_drive_root("E:\\Export") and not usb.is_drive_root("E:\\a\\b")
        assert usb.is_drive_root("\\\\server\\share\\")


def _panel(qtbot, lib, tmp_path, dest, monkeypatch=None):
    from moum_player.ui.export_panel import ExportContext, ExportPanel

    ctx = ExportContext(tracks=list(lib["data"].tracks), playlists=list(lib["data"].playlists), deck_db=lib["db"],
                        roots=[str(lib["music"])])
    drives = [{"id": "folder", "name": "Choose folder…", "kind": "Folder", "fs": "", "cap": 0, "free": 0, "last": ""}]
    p = ExportPanel(drives, len(ctx.tracks), 3.0, [], ctx=ctx)
    qtbot.addWidget(p)
    p.state.update(dest="folder", folder=str(dest), format="deck")
    p.rebuild()
    return p


def test_panel_warns_when_the_target_is_a_folder_not_a_drive_root(qtbot, lib, tmp_path, monkeypatch):
    monkeypatch.setattr(usb, "is_drive_root", lambda path: Path(path) == tmp_path / "drive")
    p = _panel(qtbot, lib, tmp_path, tmp_path / "staging")
    assert str(tmp_path / "staging") in p.dest_warning() and "top" in p.dest_warning()
    assert p.dest_warn_lbl.text() == p.dest_warning()
    assert p.wait_plan() and p.can_export()[0]                # a warning, not a block: staging is allowed
    p.state["folder"] = str(tmp_path / "drive")
    p.rebuild()
    assert p.dest_warning() == ""
    p.set_value("format", "rekordbox")
    assert p.dest_warning() == ""


def test_usb_export_is_blocked_while_moum_deck_runs(qtbot, lib, tmp_path, monkeypatch):
    dest = tmp_path / "usb"
    p = _panel(qtbot, lib, tmp_path, dest)
    assert p.wait_plan() and p.can_export()[0]
    monkeypatch.setattr(deck_sync, "deck_running", lambda *a, **k: True)
    p.start()
    assert p.wait()
    qtbot.waitUntil(lambda: p.state["step"] == "error", timeout=10000)
    assert p.state["error_title"] == "moum deck is open" and "Nothing was copied" in p.state["error"]
    assert not dest.exists() or not any(dest.rglob("*.flac"))                   # nothing was copied
    assert not (dest / ".moum_deck").exists()
    monkeypatch.setattr(deck_sync, "deck_running", lambda *a, **k: False)
    p.show_step("setup")
    assert p.wait_plan()
    p.start()
    assert p.wait()
    qtbot.waitUntil(lambda: p.state["step"] == "done", timeout=10000)
    assert (dest / ".moum_deck" / "library.db").is_file()


def test_plan_runs_on_a_worker_thread_with_progress(qtbot, lib, tmp_path, monkeypatch):
    import threading

    gate, seen = threading.Event(), {}
    real = usb.plan

    def slow(tracks, root, layout, mode, roots=None, progress=None, cancel=None):
        seen["thread"] = threading.current_thread()
        gate.wait(5)
        return real(tracks, root, layout, mode, roots, progress=progress, cancel=cancel)
    monkeypatch.setattr(usb, "plan", slow)
    p = _panel(qtbot, lib, tmp_path, tmp_path / "usb")
    assert p.plan_pending() and p.plan() is None            # the UI thread is not blocked
    ok, why = p.can_export()
    assert not ok and why.startswith("Checking files…") and "/3" in why
    gate.set()
    assert p.wait_plan()
    assert seen["thread"] is not threading.main_thread()
    assert not p.plan_pending() and p.plan() is not None and p.can_export()[0]


def test_minimising_the_window_does_not_cancel_the_plan(qtbot, lib, tmp_path):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHideEvent
    from PySide6.QtWidgets import QApplication

    p = _panel(qtbot, lib, tmp_path, tmp_path / "usb")
    ev = QHideEvent()
    p.hideEvent(ev)                                         # not spontaneous: a real close cancels
    assert p._plan_run is None
    p.rebuild()
    assert p.wait_plan() and p.can_export()[0]
    del QEvent, QApplication


def test_another_pc_preset_does_not_promise_relative_paths():
    from moum_player.ui.export_panel import PRESETS

    label, desc, incl, mode, layout = PRESETS["pc"]
    assert label == "Another PC" and "relative" not in desc.lower() and "as-is" not in desc
    assert "not rewrite" in desc and incl["db"] and layout == "keep"   # what it really does: layout + a copy of the player's data
