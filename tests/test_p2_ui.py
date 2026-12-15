"""P2 import in the window: Add folder… / files / iTunes / drop -> the import screen (worker thread) ->
the player's own songs in the list (merged with deck's, also without deck), moum deck folder sources
(D6, pending + retry), several songs edited together, garbled tags, Settings › Library (music folders,
Rescan, File types), Settings › moum deck. Offscreen Qt, NullOutput, tmp data only."""
import functools
import os
import sqlite3
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player import paths
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import deck_link, importer
from moum_player.library.player_db import LibRow, PlayerDB, path_key
from moum_player.settings import Settings
from moum_player.ui import i18n
from moum_player.ui.import_panel import ImportPanel
from moum_player.ui.main_window import OWN_ID_BASE, MainWindow
from p2_helpers import deck_fingerprint, deck_sources, make_itunes_xml, make_song, sha, sjis_as_latin1
from synth import make_deck_db, write_audio


@pytest.fixture
def lib(tmp_path, deck_db_path):
    """deck knows 3 songs (real files); "incoming" holds 4 new songs + one of deck's files."""
    known = tmp_path / "deck_music"
    tracks = []
    for i in range(3):
        f = make_song(known / f"k{i}.flac", f"Known {i}", "Deck Artist", "Deck Album", track=i + 1, value=0.05 + i / 50)
        tracks.append({"rel_path": str(f), "title": f"Known {i}", "artist": "Deck Artist", "album": "Deck Album",
                       "duration_sec": 1.0, "track_number": i + 1, "bpm": 120.0, "musical_key": "8A",
                       "file_format": "flac"})
    make_deck_db(deck_db_path, tracks)
    inc = tmp_path / "incoming"
    for i in range(1, 4):
        make_song(inc / "Album N" / f"{i}.flac", f"New {i}", "Newcomer", "Album N", track=i, year=2024,
                  value=0.2 + i / 50)
    make_song(inc / "single.wav", "Single", "Solo", "", value=0.5)
    return {"known": known, "inc": inc, "tracks": tracks}


def build(qtbot, settings=None):
    register_cjk_fonts()
    win = MainWindow(settings or Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(1440, 900)
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    return win


def scanned(qtbot, p: ImportPanel) -> ImportPanel:
    p.wait()
    qtbot.waitUntil(lambda: p.step in ("review", "empty", "failed"), timeout=10000)
    return p


def finish(qtbot, p: ImportPanel) -> ImportPanel:
    p.start_run()
    p.wait()
    qtbot.waitUntil(lambda: p.step == "done", timeout=15000)
    return p


def titles(win) -> set[str]:
    return {t.display_title for t in win.cache.tracks}


# ---- the whole flow ---------------------------------------------------------------------------------------------------
def test_add_folder_saves_into_the_library_folder_and_registers_it_with_deck(qtbot, lib, deck_db_path):
    before_deck = deck_fingerprint(deck_db_path)
    before_files = {p: sha(p) for p in lib["inc"].rglob("*") if p.is_file()}
    dup = lib["inc"] / "k0.flac"
    dup.write_bytes((lib["known"] / "k0.flac").read_bytes())                 # deck's song, another copy
    win = build(qtbot)
    assert win.actions_by_name["add_folder"].shortcut().toString() == "Ctrl+O"
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    assert p.step == "review" and win.overlay is not None and win.overlay.accessibleName() == "Import"
    assert len(p.scan_res.items) == 5 and [Path(i.path).name for i in p.scan_res.duplicates] == ["k0.flac"]
    assert "Files" not in p.controls and p.controls["Duplicates"].current == "skip"     # no "Keep in place"
    assert p.controls["Change…"].isEnabled() and p.opts["mode"] == "copy"
    assert p.import_btn.text() == "Import 4 songs" and p.controls["Add to moum deck"].isChecked()
    win.grab()
    finish(qtbot, p)
    assert p.heading.lines() == ("Import finished", "4 songs added")
    assert p.link is not None and p.link.status == deck_link.ADDED
    assert {"New 1", "New 2", "New 3", "Single", "Known 0", "Known 1", "Known 2"} <= titles(win)
    own = [t for t in win.cache.tracks if t.own]
    assert len(own) == 4 and all(t.id >= OWN_ID_BASE for t in own)
    assert len(win.cache.tracks) == 7                                       # deck's 3 + 4 new (no doubles)
    dest = paths.default_music_dir()
    assert all(Path(t.path).is_relative_to(dest) for t in own)            # saved into the library folder
    assert deck_sources(deck_db_path) == [("folder", str(dest))]
    assert deck_fingerprint(deck_db_path) == before_deck                   # only library_sources changed
    assert {p: sha(p) for p in lib["inc"].rglob("*") if p.is_file() and p.name != "k0.flac"} == before_files
    assert win.music_folders() == [(str(dest), "copy")]
    p.buttons["Done"].click()
    assert win.overlay is None
    win.close()
    # a new session: the songs are still there (player.db), even when moum deck's database is gone
    os.remove(deck_db_path)
    win2 = build(qtbot)
    assert titles(win2) == {"New 1", "New 2", "New 3", "Single"} and win2.banner.isVisible()
    assert win2.page.page() == "songs"


def test_copy_and_organise(qtbot, lib, deck_db_path):
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    p.set_option("mode", "copy")
    assert Settings().get("import_mode") == "copy"                          # remembered
    assert p.controls["Folder layout"].text() == "Artist / Album / 01 Title"
    assert p.controls["Change…"].isEnabled()
    finish(qtbot, p)
    dest = paths.default_music_dir()
    got = sorted(str(Path(t.path).relative_to(dest)).replace(os.sep, "/") for t in win.cache.tracks if t.own)
    assert got == ["Newcomer/Album N/01 New 1.flac", "Newcomer/Album N/02 New 2.flac",
                   "Newcomer/Album N/03 New 3.flac", "Solo/Unknown Album/Single.wav"]
    assert (lib["inc"] / "single.wav").is_file()                            # originals stay
    assert deck_sources(deck_db_path) == [("folder", str(dest))]
    assert win.music_folders() == [(str(dest), "copy")]


def test_import_without_deck_database_keeps_pending_and_registers_later(qtbot, lib, deck_db_path, monkeypatch):
    backup = deck_db_path.read_bytes()
    os.remove(deck_db_path)
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    assert not p.controls["Add to moum deck"].isEnabled()                   # nothing to add to
    finish(qtbot, p)
    assert not deck_db_path.exists()                                         # never created
    assert len([t for t in win.cache.tracks if t.own]) == 4
    assert win.deck_pending() == []                                          # deck switched off for this import
    # the same with deck present but busy -> pending, then retried
    deck_db_path.write_bytes(backup)
    win.load_library(force=True)
    monkeypatch.setattr(deck_link, "register_folders",
                        functools.partial(deck_link.register_folders, busy_timeout_ms=100, retry_delays=(0.01,)))
    locker = sqlite3.connect(deck_db_path, isolation_level=None)
    locker.execute("BEGIN EXCLUSIVE")
    other = lib["inc"].parent / "more"
    make_song(other / "m.flac", "More", "M", "MA", value=0.8)
    p = scanned(qtbot, win.start_import([str(other)]))
    assert p.controls["Add to moum deck"].isChecked()
    finish(qtbot, p)
    assert p.link.status == deck_link.LOCKED and "busy" in p.deck_text()
    dest = str(paths.default_music_dir())
    assert win.deck_pending() == [dest]
    locker.execute("ROLLBACK")
    locker.close()
    job = win.retry_deck_pending(force=True)
    assert job is not None
    win.wait_jobs()
    qtbot.waitUntil(lambda: win.deck_pending() == [], timeout=5000)
    assert deck_sources(deck_db_path) == [("folder", dest)]


def test_add_imported_folders_to_deck_can_be_turned_off(qtbot, lib, deck_db_path):
    s = Settings()
    s.set("deck_register", False)
    s.save()
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    assert not p.controls["Add to moum deck"].isChecked()
    finish(qtbot, p)
    assert deck_sources(deck_db_path) == [] and p.link is None and "turned off" in p.deck_text()
    win.open_settings("deck")
    sp = win.settings_panel()
    t = sp.controls["Add imported folders to moum deck"]
    assert not t.isChecked()
    t.setChecked(True)
    assert Settings().get("deck_register") is True


def test_cancel_while_copying_keeps_what_was_done(qtbot, lib, deck_db_path, monkeypatch):
    import time

    real = importer.copy_file

    def slow(src, dst, cancel=None):
        time.sleep(0.25)
        return real(src, dst, cancel)

    monkeypatch.setattr(importer, "copy_file", slow)
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    p.set_option("mode", "copy")
    p.start_run()
    assert p.busy() and p.step == "running"
    qtbot.wait(350)
    win.close_overlay()                                                      # Esc while running = Cancel
    assert win.overlay is not None
    p.wait()
    qtbot.waitUntil(lambda: p.step == "done", timeout=10000)
    assert p.run_res.cancelled and p.heading.lines()[0] == "Import cancelled"
    n = len(p.run_res.added)
    assert 0 < n < 4
    dest = paths.default_music_dir()
    assert len([f for f in dest.rglob("*") if f.is_file()]) == n
    assert not list(dest.rglob("*" + importer.PART_SUFFIX))
    assert len([t for t in win.cache.tracks if t.own]) == n
    assert win.deck_pending() == [str(dest)] and deck_sources(deck_db_path) == []   # registered on the next retry


def test_nothing_to_import_and_unreadable_itunes(qtbot, lib, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "a.wma").write_bytes(b"OggS")
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(empty)]))
    assert p.step == "empty" and p.heading.lines() == ("Nothing to import", "No music files found")
    p.buttons["Close"].click()
    assert win.overlay is None
    bad = tmp_path / "Library.xml"
    bad.write_text("<plist>nope")
    p = scanned(qtbot, win.start_import([], itunes_xml=str(bad)))
    assert p.step == "failed" and p.heading.lines()[1] == "Something went wrong"


def test_itunes_library_from_the_file_menu(qtbot, lib, tmp_path, monkeypatch):
    media = tmp_path / "iTunes Media"
    a = make_song(media / "Music" / "X" / "Y" / "1.flac", "", "", "", value=0.33)
    xml = make_itunes_xml(tmp_path / "Library.xml", [{"path": a, "Name": "From iTunes", "Artist": "XA",
                                                       "Album": "XB"}], music_folder=media)
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", lambda *a, **k: (str(xml), ""))
    win = build(qtbot)
    win.actions_by_name["import_itunes"].trigger()
    p = scanned(qtbot, win.import_panel())
    assert p.itunes_xml == str(xml) and len(p.scan_res.items) == 1
    finish(qtbot, p)
    assert "From iTunes" in titles(win)
    dest = paths.default_music_dir()
    assert win.music_folders() == [(str(dest), "copy")]
    assert (dest / "XA" / "XB" / "From iTunes.flac").is_file() and a.is_file()    # copied; the original stays


def test_menu_entries_and_empty_state_open_the_import(qtbot, lib, tmp_path, deck_db_path, monkeypatch):
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getExistingDirectory", lambda *a, **k: str(lib["inc"]))
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileNames",
                        lambda *a, **k: ([str(lib["inc"] / "single.wav")], ""))
    os.remove(deck_db_path)
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    assert win.page.page() == "empty" and win.page.empty.add_btn.isEnabled()
    win.page.empty.add_btn.click()
    p = scanned(qtbot, win.import_panel())
    assert p.inputs == [str(lib["inc"])]
    win.close_overlay()
    win.actions_by_name["add_files"].trigger()
    p = scanned(qtbot, win.import_panel())
    assert [Path(i.path).name for i in p.scan_res.items] == ["single.wav"]
    finish(qtbot, p)
    win.close_overlay()
    assert win.page.page() == "songs" and titles(win) == {"Single"}
    assert Settings().get("last_import_dir") == str(lib["inc"])
    A = win.actions_by_name
    assert not A["import"].isEnabled() and "later stage" in A["import"].toolTip()


def test_itunes_songs_on_another_computer_wait_for_include(qtbot, lib, tmp_path):
    """Review S5: a Library.xml that points at another computer is not followed until the person asks."""
    a = make_song(tmp_path / "m" / "1.flac", "Here", "X", "Y", value=0.3)
    xml = make_itunes_xml(tmp_path / "Library.xml", [{"path": a, "Name": "Here"},
                                                     {"path": a, "raw_location": "file://far-host/share/2.flac"}])
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([], itunes_xml=str(xml)))
    assert p.step == "review" and p.scan_res.itunes_network == 1 and len(p.scan_res.items) == 1
    assert "Include them" in p.controls and "1" in p._left_out_text()
    p.controls["Include them"].click()
    p = scanned(qtbot, p)
    assert p.include_network and p.scan_res.itunes_network == 0 and p.scan_res.itunes_missing == 1
    assert "Include them" not in p.controls


def test_drop_folders_and_an_itunes_xml(qtbot, lib, tmp_path):
    win = build(qtbot)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(lib["inc"]))])
    enter = QDragEnterEvent(QPoint(400, 400), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    win.dragEnterEvent(enter)
    assert enter.isAccepted() and win._drop_hint.isVisible()
    win.grab()
    drop = QDropEvent(QPointF(400, 400), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    win.dropEvent(drop)
    assert not win._drop_hint.isVisible()
    p = scanned(qtbot, win.import_panel())
    assert p.inputs == [str(lib["inc"])]
    win.close_overlay()
    a = make_song(tmp_path / "it" / "a.flac", "Dropped XML", "D", "E")
    xml = make_itunes_xml(tmp_path / "Library.xml", [{"path": a, "Name": "Dropped XML"}])
    win.import_dropped([str(xml)])
    p = scanned(qtbot, win.import_panel())
    assert p.itunes_xml == str(xml)
    # nothing else can be dropped while an overlay is open
    enter2 = QDragEnterEvent(QPoint(10, 10), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
    win.dragEnterEvent(enter2)
    assert not enter2.isAccepted()


# ---- garbled tags --------------------------------------------------------------------------------------------------------
def test_garbled_tags_are_repaired_on_import_and_from_the_song_menu(qtbot, lib, tmp_path):
    g = make_song(tmp_path / "jp" / "a.wav", sjis_as_latin1("夜に駆ける"), sjis_as_latin1("ヨアソビ"), "Single",
                  latin1=True)
    g2 = make_song(tmp_path / "jp2" / "b.wav", sjis_as_latin1("群青"), "YOASOBI", "", latin1=True, value=0.6)
    before = sha(g)
    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(g.parent)]))
    assert p.controls["Repair garbled tags"].isChecked()
    finish(qtbot, p)
    win.close_overlay()
    assert "夜に駆ける" in titles(win) and sha(g) == before                     # the file is not changed
    t = next(t for t in win.cache.tracks if t.display_title == "夜に駆ける")
    assert t.artist == "ヨアソビ"
    # import without the repair; then the song menu offers Fix garbled tags…
    p = scanned(qtbot, win.start_import([str(g2.parent)]))
    p.controls["Repair garbled tags"].setChecked(False)
    assert Settings().get("import_fix_garbled") is False
    finish(qtbot, p)
    win.close_overlay()
    bad = next(t for t in win.cache.tracks if t.title == sjis_as_latin1("群青"))
    assert win.garbled_in([bad]) and not win.garbled_in([t])
    fp = win.open_fix_garbled([bad])
    assert fp is not None and len(fp.rows) == 1 and fp.fix_btn.text() == "Fix 1"
    win.grab()
    fp.fix_btn.click()
    assert win.overlay is None and "群青" in titles(win)
    win.close()
    win2 = build(qtbot)
    assert "群青" in titles(win2)                                              # saved (player.db override)


def test_edit_properties_offers_the_repair(qtbot, lib, tmp_path):
    g = make_song(tmp_path / "jp" / "a.wav", sjis_as_latin1("テスト"), "A", "B", latin1=True)
    s = Settings()
    s.set("import_fix_garbled", False)
    s.save()
    win = build(qtbot)
    finish(qtbot, scanned(qtbot, win.start_import([str(g)])))
    win.close_overlay()
    t = next(t for t in win.cache.tracks if t.own)
    win.edit_track(t)
    panel = win.overlay.panel
    assert panel.use_fix_btn is not None
    panel.use_fix_btn.click()
    assert panel.fields["title"].text() == "テスト"
    panel.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert "テスト" in titles(win)
    # nothing garbled: no suggestion row, and Settings › Library › Find… says so
    win.edit_track(next(t for t in win.cache.tracks if t.title == "Known 0"))
    assert win.overlay.panel.use_fix_btn is None
    win.close_overlay()
    assert win.open_fix_garbled() is None and "No garbled" in win.toast_text()


# ---- several songs at once ---------------------------------------------------------------------------------------------
def test_edit_several_songs_together(qtbot, lib, deck_db_path):
    before = deck_fingerprint(deck_db_path)
    win = build(qtbot)
    finish(qtbot, scanned(qtbot, win.start_import([str(lib["inc"])])))
    win.close_overlay()
    v = win.songs_pane
    want = {"New 1", "Single", "Known 0"}
    sm = v.selectionModel()
    for r, t in enumerate(v.tmodel.tracks):
        if t.display_title in want:
            sm.select(v.tmodel.index(r), sm.SelectionFlag.Select)
    assert win._edit_target()[0] == "multi"
    win.actions_by_name["edit"].trigger()
    p = win.overlay.panel
    assert p.kind == "multi" and p.heading.lines() == ("Edit properties", "3 songs")
    assert list(p.fields) == ["artist", "album_artist", "album", "genre", "year", "disc_total", "disc_no",
                              "composer", "comment",                                  # U-9
                              "label", "catalog_no", "purchase_date", "price"]       # + purchase details (E)
    assert p.fields["artist"].text() == "" and p.fields["artist"].placeholderText() == "Mixed"
    assert "artist" in p.mixed and p.art_btn is not None
    p.fields["genre"].setText("Ambient")
    p.chips["bandcamp"].click()
    win.grab()
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    assert win.overlay is None
    ts = {t.display_title: t for t in win.cache.tracks}
    for name in want:
        assert ts[name].genre == "Ambient" and ts[name].source == "bandcamp"
    assert ts["New 1"].artist == "Newcomer" and ts["Single"].artist == "Solo"      # Mixed left alone
    assert ts["Known 0"].artist == "Deck Artist" and ts["New 2"].genre == ""
    assert deck_fingerprint(deck_db_path) == before                              # deck untouched by edits


def test_edit_several_songs_can_write_tags_to_copies(qtbot, lib, tmp_path):
    from moum_player.library.tag_writer import read_tags

    win = build(qtbot)
    p = scanned(qtbot, win.start_import([str(lib["inc"] / "Album N")]))
    p.set_option("mode", "copy")
    finish(qtbot, p)
    win.close_overlay()
    own = [t for t in win.cache.tracks if t.own]
    win.edit_multi(own)
    p = win.overlay.panel
    assert p.fields["album"].text() == "Album N" and "album" not in p.mixed
    p.fields["album"].setText("Album N (Deluxe)")
    p.tags.setChecked(True)
    p.save_btn.click()
    win.wait_jobs()                     # the tags are written behind a progress panel
    for t in own:
        tags = read_tags(t.path)
        assert tags["album"] == "Album N (Deluxe)" and tags["title"].startswith("New ")
    assert all(read_tags(lib["inc"] / "Album N" / f"{i}.flac")["album"] == "Album N" for i in (1, 2, 3))


# ---- Settings › Library -------------------------------------------------------------------------------------------------
def test_settings_library_folders_rescan_and_file_types(qtbot, lib, monkeypatch):
    s = Settings()
    s.set("import_dest", str(lib["inc"]))       # songs already inside the library folder are not copied again
    s.save()
    win = build(qtbot)
    p = finish(qtbot, scanned(qtbot, win.start_import([str(lib["inc"])])))
    assert p.run_res.reused == 4 and {Path(t.path).parent for t in win.cache.tracks if t.own} == {
        lib["inc"], lib["inc"] / "Album N"}
    win.open_settings("library")
    sp = win.settings_panel()
    assert sp.controls["Add folder"].isEnabled() and sp.controls["Add files"].isEnabled()
    assert sp.controls["Rescan now"].isEnabled() and sp.controls["Change library folder"].isEnabled()
    rows = [r for r in sp.folder_rows if r.accessibleName() == str(lib["inc"])]
    assert len(rows) == 1 and not rows[0].x.isVisibleTo(sp)              # the library folder: shown, not removable
    assert sp.controls["type:flac"].isEnabled() and sp.controls["type:ogg"].isEnabled()     # OGG plays now
    sp.controls["type:ogg"].click()
    assert "ogg" not in Settings().get("import_types")
    sp = win.settings_panel()
    sp.controls["type:ogg"].click()
    assert "ogg" in Settings().get("import_types")
    sp = win.settings_panel()
    # File types: off -> not imported next time
    sp.controls["type:wav"].click()
    assert "wav" not in Settings().get("import_types")
    sp = win.settings_panel()
    assert sp.controls["type:wav"].bg == "RAISED"
    sp.controls["type:wav"].click()
    assert "wav" in Settings().get("import_types")
    # Rescan: a file deleted, one changed
    (lib["inc"] / "single.wav").unlink()
    make_song(lib["inc"] / "Album N" / "1.flac", "New 1 (edit)", "Newcomer", "Album N", track=1, value=0.9)
    st = os.stat(lib["inc"] / "Album N" / "1.flac")
    os.utime(lib["inc"] / "Album N" / "1.flac", (st.st_atime, st.st_mtime + 10))
    win.settings_panel().controls["Rescan now"].click()
    win.wait_jobs()
    qtbot.waitUntil(lambda: win._rescan_job is None, timeout=5000)
    assert "1 changed, 1 missing" in win.toast_text()
    assert "New 1 (edit)" in titles(win)
    assert next(t for t in win.cache.tracks if t.display_title == "Single").missing
    assert Settings().get("last_rescan")
    # a folder added before imports were copied: listed apart; removing it takes its songs out (files stay),
    # Undo brings them back
    old = lib["inc"].parent / "old_music"
    f = make_song(old / "O" / "P" / "1.flac", "Old one", "O", "P", value=0.7)
    win.pdb.add_library([LibRow(path=str(f), title="Old one", artist="O", album="P")])
    win.pdb.add_folders([(str(old), "link")])
    win._own_changed()
    win.open_settings("library")
    sp = win.settings_panel()
    r = next(r for r in sp.folder_rows if r.accessibleName() == str(old))
    assert r.x.isEnabled()
    r.x.click()
    assert "Old one" not in titles(win) and f.is_file()
    win.toast.button("Undo").click()
    assert "Old one" in titles(win)


def test_m4a_type_needs_ffmpeg(qtbot, lib, monkeypatch):
    from moum_player import ffmpeg_setup

    monkeypatch.setattr(ffmpeg_setup, "locate", lambda: None)
    win = build(qtbot)
    win.open_settings("library")
    c = win.settings_panel().controls["type:m4a"]
    assert not c.isEnabled() and "ffmpeg" in c.toolTip()


def test_settings_deck_shows_pending_and_retry(qtbot, lib, deck_db_path):
    db = PlayerDB()
    db.add_deck_pending([str(lib["inc"])], "locked")
    db.close()
    win = build(qtbot)
    win.open_settings("deck")
    sp = win.settings_panel()
    assert "wait" in sp.row("Add imported folders to moum deck").hint.text()
    sp.controls["Retry now"].click()
    win.wait_jobs()
    qtbot.waitUntil(lambda: win.deck_pending() == [], timeout=5000)
    assert deck_sources(deck_db_path) == [("folder", str(lib["inc"]))]
    assert "Retry now" not in win.settings_panel().controls


def test_pending_registration_is_retried_by_the_timer(qtbot, lib, deck_db_path):
    db = PlayerDB()
    db.add_deck_pending([str(lib["inc"])], "no_db")
    db.close()
    win = build(qtbot)
    win._deck_retry_at = 0
    for _ in range(30):
        win.tick()
    win.wait_jobs()
    qtbot.waitUntil(lambda: win.deck_pending() == [], timeout=5000)
    assert deck_sources(deck_db_path) == [("folder", str(lib["inc"]))]


# ---- languages / themes -----------------------------------------------------------------------------------------------------
def test_import_screens_in_japanese_have_every_text(qtbot, lib, tmp_path):
    g = make_song(lib["inc"] / "jp.wav", sjis_as_latin1("テスト"), "A", "B", latin1=True, value=0.7)
    (lib["inc"] / "x.wma").write_bytes(b"OggS")
    win = build(qtbot)
    win.set_language("ja")
    p = scanned(qtbot, win.start_import([str(lib["inc"]), str(lib["known"] / "k1.flac")]))
    p.set_option("mode", "copy")
    win.grab()
    from PySide6.QtWidgets import QLabel

    hints = " ".join(w.text() for w in p.findChildren(QLabel))
    assert "コピー" in hints and "文字化け" in hints and "重複" in hints
    finish(qtbot, p)
    win.grab()
    win.open_settings("library")
    win.grab()
    win.open_settings("deck")
    win.grab()
    assert i18n.missing() == set()
    win.set_language("en")
    assert g.exists()


def test_settings_library_lists_deck_folders_from_deck_not_from_song_paths(qtbot, tmp_path, deck_db_path):
    """Songs one level deeper (Artist / Album / Disc 1 / file) used to turn their artist folders into
    "moum deck folders" that could not be removed. The list is deck's own library sources now."""
    music = tmp_path / "Music"
    tracks = []
    for i, rel in enumerate(("A/Al/1.flac", "B/Bl/Disc 1/1.flac", "C/Cl/Disc 2/2.flac")):
        f = make_song(music / rel, f"T{i}", rel[0], rel[2:4], value=0.1 + i / 20)
        tracks.append({"rel_path": str(f), "title": f"T{i}", "artist": rel[0], "album": rel[2:4],
                       "duration_sec": 1.0, "file_format": "flac"})
    make_deck_db(deck_db_path, tracks)
    deck_link.register_folders(deck_db_path, [str(music)])
    s = Settings()
    s.set("import_dest", str(music))
    s.save()
    win = build(qtbot)
    assert win.library_folders() == [deck_link.deck_notation(music)] or len(win.library_folders()) == 1
    win.open_settings("library")
    sp = win.settings_panel()
    shown = [r.accessibleName() for r in sp.folder_rows]
    assert shown == [str(music)]                     # just the library folder: deck's folder is the same one
    assert not any(n.endswith(("\\B", "\\C", "/B", "/C")) for n in shown)


def test_cancel_while_reading_closes_the_panel(qtbot, lib, monkeypatch):
    """A3: Cancel (or Esc) while the folder is read: the panel closes and nothing stays busy."""
    import time
    from moum_player.library import importer as imp

    def slow_scan(inputs, types, ffmpeg, index, progress=None, cancel=None, **kw):
        for _ in range(500):
            if cancel():
                return imp.ScanResult(cancelled=True)
            time.sleep(0.01)
        return imp.ScanResult()

    monkeypatch.setattr(imp, "scan", slow_scan)
    win = build(qtbot)
    p = win.start_import([str(lib["inc"])])
    assert p.busy()
    win.close_overlay()                                # what Cancel, Esc and a click outside do
    p.wait()
    qtbot.waitUntil(lambda: win.overlay is None, timeout=5000)
    assert not p.busy()
    assert win.start_import([str(lib["inc"])]) is not None      # nothing refuses new work
