"""Songs inside an "_original" folder (the pre-conversion copy an older converter left next to the converted file)
are never imported and are hidden if they are already in the library. Synthetic files in tmp only."""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.library import deck_reader, folder_watch as fw, importer, relink, skip_folders
from moum_player.library.models import OK
from moum_player.library.player_db import LibRow
from moum_player.settings import Settings
from moum_player.ui import i18n
from p2_helpers import make_song, sha
from synth import make_deck_db, write_audio
from test_ui_u3 import build
from platform_marks import windows_only


@pytest.fixture(autouse=True)
def _default_names():
    skip_folders.configure(None)
    yield
    skip_folders.configure(None)


def wav(p):
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(write_audio(p, 800, 8000, channels=1, value=0.05, subtype="PCM_16"))


def tree(root):
    """Album with a real file and the pre-conversion copy; other spellings; look-alike folder names."""
    keep = [wav(root / "Artist" / "Album" / "01 Song.wav"),
            wav(root / "Artist" / "Originals" / "02 Song.wav"),
            wav(root / "Artist" / "original_mix" / "03 Song.wav"),
            wav(root / "Artist" / "my_original" / "04 Song.wav")]
    drop = [wav(root / "Artist" / "Album" / "_original" / "01 Song.wav"),
            wav(root / "Artist" / "Album2" / "_ORIGINAL" / "x" / "y" / "05 Song.wav"),
            wav(root / "_Original" / "06 Song.wav")]
    return keep, drop


# ---- the name check -------------------------------------------------------------------------------------------------
def test_is_skipped_matches_whole_folder_names_any_depth_any_case():
    f = skip_folders.is_skipped
    assert f(r"D:\m\Album\_original\01 Song.m4a") and f("D:/m/_ORIGINAL/a/b/c.flac") and f("_Original/x.wav")
    assert not f(r"D:\m\Originals\01.m4a") and not f("D:/m/original_mix/a.flac") and not f("D:/m/_original2/a.flac")
    assert not f("D:/m/Album/_original")                    # the last part is the file name, not a folder
    assert skip_folders.keep(["a/_original/b.wav", "a/b.wav"]) == ["a/b.wav"]
    skip_folders.configure(["Raw", "  Pre  Convert "])
    assert f("x/raw/a.wav") and f("x/pre convert/a.wav") and not f("x/_original/a.wav")
    skip_folders.configure([])
    assert not f("x/_original/a.wav")


def test_validate_names():
    ok, bad = skip_folders.validate(["_original", "  _ORIGINAL ", "", "a/b", "..", "x:y", "Raw  Files", "q" * 101, "end."])
    assert ok == ["_original", "Raw Files"]
    assert bad == ["a/b", "..", "x:y", "q" * 101, "end."]
    assert skip_folders.clean(None) == [] and skip_folders.clean(["a", 3, "A"]) == ["a"]


def test_settings_default_and_cleaning(tmp_path):
    assert Settings(tmp_path / "s.json").get("skip_folder_names") == ["_original"]
    s = Settings(tmp_path / "s.json")
    s.set("skip_folder_names", ["Raw", "a/b"])
    s.save()
    assert Settings(tmp_path / "s.json").get("skip_folder_names") == ["Raw"]
    (tmp_path / "t.json").write_text('{"skip_folder_names": "x"}', encoding="utf-8")
    assert Settings(tmp_path / "t.json").get("skip_folder_names") == ["_original"]


# ---- import / rescan / watch ----------------------------------------------------------------------------------------
def test_scan_skips_original_folders_but_not_look_alikes(tmp_path):
    keep, drop = tree(tmp_path / "in")
    res = importer.scan([str(tmp_path / "in")], types=["wav"])
    assert sorted(it.path for it in res.items) == sorted(os.path.abspath(p) for p in keep)
    assert sorted(importer.iter_files(tmp_path / "in")) == sorted(keep)


def test_add_files_and_dropped_files_skip_them_too(tmp_path):
    keep, drop = tree(tmp_path / "in")
    res = importer.scan([drop[0], keep[0], drop[1]], types=["wav"])
    assert [it.path for it in res.items] == [os.path.abspath(keep[0])] and res.skipped_folders == 2


def test_itunes_import_skips_them(tmp_path):
    keep, drop = tree(tmp_path / "in")
    tracks = [SimpleNamespace(path=p, title="", artist="", album="", genre="", album_artist="", year=None,
                              track_number=None, disc_number=None, duration_sec=0, bpm=None, date_added="")
              for p in (keep[0], drop[0])]
    it = SimpleNamespace(tracks=tracks, missing=0, other=0, music_folder=None)
    res = importer.scan([], types=["wav"], itunes=it)
    assert [x.path for x in res.items] == [os.path.abspath(keep[0])]


def test_setting_change_applies_to_the_next_scan(tmp_path):
    tree(tmp_path / "in")
    skip_folders.configure(["Originals"])
    res = importer.scan([str(tmp_path / "in")], types=["wav"])
    got = {os.path.relpath(it.path, tmp_path / "in") for it in res.items}
    assert os.path.join("Artist", "Originals", "02 Song.wav") not in got
    assert os.path.join("Artist", "Album", "_original", "01 Song.wav") in got


def test_rescan_ignores_rows_in_skipped_folders(tmp_path):
    keep, drop = tree(tmp_path / "in")
    gone = str(tmp_path / "in" / "Z" / "_original" / "gone.wav")                  # not on disk
    rows = [LibRow(path=drop[0]), LibRow(path=gone), LibRow(path=str(tmp_path / "in" / "Z" / "gone2.wav"))]
    r = importer.rescan(rows)
    assert [x.path for x in r.missing] == [rows[2].path] and r.checked == 1


def test_folder_watch_snapshot_skips_them(tmp_path):
    keep, drop = tree(tmp_path / "in")
    s = fw.snapshot([str(tmp_path / "in")], ["wav"])
    assert sorted(v[0] for v in s.values()) == sorted(keep)


# ---- deck tracks, health check, relink -------------------------------------------------------------------------------
def test_deck_tracks_under_original_are_hidden_and_the_db_is_untouched(tmp_path):
    root = tmp_path / "deckmusic"
    rows = [{"rel_path": str(root / "A" / "01.m4a"), "title": "Song"},
            {"rel_path": str(root / "A" / "_original" / "01.m4a"), "title": "Song"},
            {"rel_path": "B/_Original/02.m4a", "title": "Other"},
            {"rel_path": "B/Originals/03.m4a", "title": "Third"}]
    db = make_deck_db(tmp_path / "deck.db", rows, [("PL", [1, 2, 3])])
    before = sha(db)
    d = deck_reader.read_library(db)
    assert d.status == OK and [t.title for t in d.tracks] == ["Song", "Third"] and d.hidden == 2
    assert d.playlists[0].track_ids == [1]
    assert len(deck_reader.read_library(db, skip_names=()).tracks) == 4
    assert sha(db) == before


def test_health_check_and_relink_do_not_count_them(tmp_path):
    from moum_player.library import health_check

    rows = [LibRow(path=str(tmp_path / "A" / "_original" / "x.m4a"), missing=True),
            LibRow(path=str(tmp_path / "A" / "y.m4a"), missing=True)]
    assert [r.path for r in relink.missing_rows(rows)] == [rows[1].path]
    assert health_check.run([], rows, check_covers=False).missing == 1


# ---- the window -------------------------------------------------------------------------------------------------------
def titles_of(win):
    return sorted(t.display_title for t in win.cache.tracks)


@pytest.fixture
def world(tmp_path, deck_db_path):
    music = tmp_path / "mus"
    deck_rows = [{"rel_path": wav(music / "D" / "d1.wav"), "title": "Deck One", "artist": "D", "album": "DA"},
                 {"rel_path": wav(music / "D" / "_original" / "d1.wav"), "title": "Deck One", "artist": "D",
                  "album": "DA"}]
    make_deck_db(deck_db_path, deck_rows)
    return music


def add_own(win, music):
    good = make_song(music / "O" / "o1.wav", "Own One", "O", "OA")
    old = make_song(music / "O" / "_original" / "o1.wav", "Own One", "O", "OA")
    win.pdb.add_library([LibRow(path=str(good), title="Own One", artist="O", album="OA"),
                         LibRow(path=str(old), title="Own One", artist="O", album="OA")])
    win._own_rows = win._load_own_rows()
    win._own_tracks = None


def test_existing_entries_are_hidden_with_a_toast_and_undo(qtbot, world):
    win = build(qtbot)
    add_own(win, world)
    win.load_library(force=True)
    assert titles_of(win) == ["Deck One", "Own One"]                      # each song once
    assert win._own_hidden == 1
    assert win.toast_text() == "Left out of the library: 2 songs in folders not to read (_original)"
    assert len(win.pdb.library_rows()) == 2 and (world / "O" / "_original" / "o1.wav").is_file()    # nothing deleted
    win.toast.hide()
    win.load_library(force=True)
    assert win.toast_text() == ""                                         # told once for this count
    win._notify_skipped(3)
    win.toast.button("Undo").click()
    QApplication.processEvents()
    assert titles_of(win) == ["Deck One", "Deck One", "Own One", "Own One"]
    assert len(win.pdb.library_rows()) == 2


def test_setting_change_refreshes_the_library(qtbot, world):
    win = build(qtbot)
    add_own(win, world)
    win.load_library(force=True)
    assert len(win.cache.tracks) == 2
    win.set_setting("skip_folder_names", [])
    assert len(win.cache.tracks) == 4 and win.settings.get("skip_folder_names") == []
    win.set_setting("skip_folder_names", ["_original"])
    assert len(win.cache.tracks) == 2


def test_exports_leave_them_out(qtbot, world):
    from moum_player.ui.export_ctx import build_context

    win = build(qtbot)
    add_own(win, world)
    win.load_library(force=True)
    win.undo_skipped()                                                    # shown again ...
    assert len(win.cache.tracks) == 4
    ctx = build_context(win)                                              # ... but never exported
    assert [t.path for t in ctx.tracks if "_original" in t.path] == [] and len(ctx.tracks) == 2


def test_settings_row_and_editor_validate(qtbot, world):
    win = build(qtbot)
    win.open_settings("library")
    p = win.settings_panel()
    assert "Folder names not to read" in p.controls
    p.controls["Folder names not to read"].click()
    panel = win.overlay.panel
    assert panel.lines() == ["_original"]
    panel.box.setPlainText("_original\nBad/Name")
    panel.save_btn.click()
    assert win.overlay is not None and not panel.error.isHidden()                       # refused, stays open
    assert win.settings.get("skip_folder_names") == ["_original"]
    panel.box.setPlainText("  Raw Files \n_ORIGINAL\nraw files\n\nPre")
    panel.save_btn.click()
    assert win.overlay is None
    assert win.settings.get("skip_folder_names") == ["Raw Files", "_ORIGINAL", "Pre"]
    assert skip_folders.is_skipped("x/pre/a.wav")
    win.open_skip_folders()
    win.overlay.panel.box.setPlainText("")
    win.overlay.panel.cancel_btn.click()
    assert win.settings.get("skip_folder_names") == ["Raw Files", "_ORIGINAL", "Pre"]


def test_japanese_strings(qtbot, world):
    win = build(qtbot)
    win.set_language("ja")
    i18n.clear_missing()
    add_own(win, world)
    win.settings.set("skip_hidden_notified", 0)
    win.load_library(force=True)
    assert win.toast_text() == "読み込まないフォルダー(_original)の中の曲をライブラリから外しました: 2曲"
    win.open_settings("library")
    win.settings_panel().controls["Folder names not to read"].click()
    panel = win.overlay.panel
    assert panel.save_btn.text() == "保存"
    panel.box.setPlainText("a/b")
    panel.save_btn.click()
    assert "フォルダー名として使えません" in panel.error.text()
    panel.cancel_btn.click()
    assert not [m for m in i18n.missing() if "older" in m.lower() or "skip" in m.lower() or "_original" in m], i18n.missing()


# ---- review follow-ups: the import panel says what was left out, the toast uses the real names ----------------------
@windows_only
def test_scan_counts_files_in_pruned_folders_audio_only(tmp_path):
    keep, drop = tree(tmp_path / "in")
    (tmp_path / "in" / "_original" / "cover.jpg").write_bytes(b"x")
    res = importer.scan([str(tmp_path / "in")], types=["wav"])
    assert res.skipped_folders == 3                                       # the three audio files, not the jpg


def test_names_label_is_short():
    assert skip_folders.label(["_original"]) == "_original"
    assert skip_folders.label(["a", "B", "a"]) == "a / B"
    assert skip_folders.label(["x" * 60]) == "x" * 23 + "…"
    long = skip_folders.label([f"folder_number_{i}" for i in range(20)])
    assert len(long) <= 60 and long.endswith("…") and long.startswith("folder_number_0 / ")


def test_too_many_names_has_its_own_message(qtbot, world):
    assert not skip_folders.too_many([f"n{i}" for i in range(50)]) and skip_folders.too_many([f"n{i}" for i in range(51)])
    assert skip_folders.validate([f"n{i}" for i in range(51)])[1] == [] and len(skip_folders.validate([f"n{i}" for i in range(51)])[0]) == 50
    win = build(qtbot)
    win.open_skip_folders()
    panel = win.overlay.panel
    panel.box.setPlainText("\n".join(f"n{i}" for i in range(51)))
    panel.save_btn.click()
    assert win.overlay is not None and panel.error.text() == "At most 50 folder names." and not panel.error.isHidden()
    win.set_language("ja")
    panel.save_btn.click()
    assert panel.error.text() == "フォルダー名は50個までです。"
    panel.box.setPlainText("\n".join(f"n{i}" for i in range(50)))
    panel.save_btn.click()
    assert win.overlay is None and len(win.settings.get("skip_folder_names")) == 50


def test_toast_uses_the_configured_names_and_counts_a_file_once(qtbot, world):
    win = build(qtbot)
    deck_old = str(world / "D" / "_original" / "d1.wav")                  # moum deck has it ...
    win.pdb.add_library([LibRow(path=deck_old, title="Deck One", artist="D", album="DA")])     # ... and so does player.db
    win._own_rows = win._load_own_rows()
    win.load_library(force=True)
    assert win._own_hidden == 1
    assert win.toast_text() == "Left out of the library: 1 song in folders not to read (_original)"     # one song, not two
    win.settings.set("skip_hidden_notified", 0)
    win.set_setting("skip_folder_names", ["Raw", "_original"])
    assert win.toast_text() == "Left out of the library: 1 song in folders not to read (Raw / _original)"


def _import_panel(qtbot, win, src):
    from test_p2_ui import scanned

    return scanned(qtbot, win.start_import([str(src)]))


def test_import_panel_says_why_nothing_was_imported(qtbot, world, tmp_path):
    drop = tmp_path / "drop"
    wav(drop / "A" / "_original" / "x.wav")
    wav(drop / "A" / "_original" / "y.wav")
    win = build(qtbot)
    p = _import_panel(qtbot, win, drop)
    assert p.step == "empty" and p.scan_res.skipped_folders == 2
    assert p.heading.lines() == ("Nothing to import", "2 songs in folders not to read (_original) were skipped.")
    skip_folders.configure(["_original", "Raw"])
    win.settings.set("skip_folder_names", ["_original", "Raw"])
    one = tmp_path / "one"
    wav(one / "_original" / "x.wav")
    p2 = _import_panel(qtbot, win, one)
    assert p2.heading.lines()[1] == "1 song in folders not to read (_original / Raw) was skipped."


def test_import_panel_review_and_done_show_the_line_in_japanese(qtbot, world, tmp_path):
    drop = tmp_path / "drop"
    wav(drop / "A" / "01.wav")
    wav(drop / "A" / "_original" / "01.wav")
    wav(drop / "A" / "_original" / "02.wav")
    win = build(qtbot)
    win.set_language("ja")
    i18n.clear_missing()
    p = _import_panel(qtbot, win, drop)
    assert p.step == "review"
    assert p._left_out_text() == "読み込まないフォルダー(_original)の中の2曲は飛ばしました。"
    from test_p2_ui import finish

    finish(qtbot, p)
    assert p._skipped_text() == "読み込まないフォルダー(_original)の中の2曲は飛ばしました。"
    assert not [m for m in i18n.missing() if "not to read" in m or "At most" in m], i18n.missing()


def test_overlapping_inputs_count_a_skipped_file_once(tmp_path):
    keep, drop = tree(tmp_path / "in")
    res = importer.scan([str(tmp_path / "in"), str(tmp_path / "in" / "Artist"), drop[0], drop[0]], types=["wav"])
    assert res.skipped_folders == 3


def test_pruned_folder_count_can_be_cancelled(tmp_path):
    tree(tmp_path / "in")
    calls = []

    def cancel():                                   # true only once the skipped folders are being counted
        calls.append(1)
        return len(calls) > 5                  # the 4 kept files pass, then a skipped one stops it

    res = importer.scan([str(tmp_path / "in")], types=["wav"], cancel=cancel)
    assert res.cancelled


def test_pruned_link_is_not_followed(tmp_path):
    out = tmp_path / "outside"
    wav(out / "a.wav")
    (tmp_path / "in").mkdir()
    try:
        os.symlink(out, tmp_path / "in" / "_original", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("no symlinks")
    assert importer.scan([str(tmp_path / "in")], types=["wav"]).skipped_folders == 0
    assert list(importer._walk_files(str(tmp_path / "in" / "_original"))) == []      # the guard itself


def test_label_total_limit_and_empty():
    assert skip_folders.label(["a" * 20, "b" * 20, "c" * 20]) == "a" * 20 + " / …"
    assert skip_folders.label([]) == "_original"
