"""Unofficial single remixes are filed in <original artist>/Remix/ (library/single_remix.py): the detector, the
import rule and its setting, and Tidy single remixes (preview, move on a worker thread, relocate + moum deck's
move request, Undo, collisions, Cancel, files outside the library folder). Offscreen Qt, tmp data only."""
import os
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from moum_player import paths
from moum_player.library import importer, organise, single_remix
from moum_player.library.player_db import LibRow, path_key
from moum_player.library.single_remix import is_single_remix, valid_dir_name
from moum_player.settings import Settings
from moum_player.ui import i18n
from moum_player.ui import tidy
from p2_helpers import make_song, sha
from synth import make_deck_db
from test_organise import T
from test_p2_ui import build


def v(title, artist="Artist", album="", **kw):
    return {"title": title, "artist": artist, "album": album, **kw}


# ---- the detector ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("title", [
    "Song (Dua Remix)", "Song [Dua Remix]", "Song - Dua Remix", "Song (Dua Edit)", "Song (Dua Bootleg)",
    "Song (Dua Bootleg Mix)", "Song (Dua Flip)", "Song (Dua VIP)", "Song (Dua Rework)", "Song (Dua Refix)",
    "Song (Dua Mashup)", "Song (Dua Mash-up)", "Song (dua REMIX)", "曲名 (Dua リミックス)", "曲名 - リミックス",
    "Song (Dua Remix) [Free DL]", "Song（Dua Remix）"])
def test_keywords_match(title):
    assert is_single_remix(v(title))


@pytest.mark.parametrize("title", [
    "Song", "Remixing Life", "Edit Me", "Song (Radio Edit)", "Song (Single Edit)", "Song (Remastered)",
    "Song (Original Mix)", "Song (Flipside)", "Song (Vipers)", "Song Remix", "", "Song (Live)"])
def test_non_keywords_do_not_match(title):
    assert not is_single_remix(v(title))


def test_single_or_album_decision():
    t = "Song (Dua Remix)"
    assert is_single_remix(v(t, album=""))                                        # no album
    assert is_single_remix(v(t, album="Song"))                                    # album = title without the remix
    assert is_single_remix(v(t, album=t))
    assert is_single_remix(v(t, album="Song - Single")) and is_single_remix(v(t, album="Song (Single)"))
    assert is_single_remix(v(t, album="Song (Dua Remix) - Single"))
    assert is_single_remix(v(t, album="Some Album"), album_count=1)              # the only track of its album
    assert not is_single_remix(v(t, album="Some Album"), album_count=4)          # a track of a real album
    assert not is_single_remix(v(t, album="Some Album"))                          # count unknown: kept
    assert not is_single_remix(v(t, album="Some Album", compilation=True), album_count=1)
    assert not is_single_remix(v(t, album="Free Stuff"), album_count=2)


def test_remix_albums_stay_albums():
    t = "Song (Dua Remix)"
    for album in ("Nurture (The Remixes)", "Song Remixes", "Remix Album", "Greatest Remixed", "リミックス・アルバム"):
        assert not is_single_remix(v(t, album=album), album_count=1), album
    assert not is_single_remix(v(t, album="", album_artist="Various Artists Remixes"))
    assert not is_single_remix(v(t, artist=""))                                   # nowhere to file it


def test_original_artist_is_the_main_artist_of_the_artist_tag():
    assert single_remix.original_artist(v("x", "Avicii feat. Aloe Blacc")) == "Avicii"
    assert single_remix.original_artist(v("x", "Earth, Wind & Fire")) == "Earth, Wind & Fire"
    assert is_single_remix(v("Song (Dua Remix)", "Avicii feat. Aloe Blacc"))


def test_folder_name_validation():
    assert valid_dir_name(" Remix ") == "Remix" and valid_dir_name("リミックス") == "リミックス"
    for bad in ("", "  ", "a/b", "a\\b", "..", ".", "CON", "a:b", "x" * 41, "name.", None, 3):
        assert valid_dir_name(bad) == "", bad
    s = Settings()
    assert s.get("remix_folder") is True and s.get("remix_folder_name") == "Remix"      # default on
    assert single_remix.remix_dir(s) == "Remix"
    s.set("remix_folder", False)
    assert single_remix.remix_dir(s) is None and single_remix.dir_name(s) == "Remix"
    s.set("remix_folder", True)
    s.set("remix_folder_name", "Bootlegs")
    assert single_remix.remix_dir(s) == "Bootlegs"
    s.set("remix_folder_name", "a/b")
    assert single_remix.dir_name(s) == "Remix"


# ---- the import rule --------------------------------------------------------------------------------------------------
@pytest.fixture
def incoming(tmp_path):
    root = tmp_path / "incoming"
    make_song(root / "sc" / "a.flac", "Song (Dua Remix)", "Avicii feat. Aloe Blacc", "", value=0.11)
    make_song(root / "sc" / "b.flac", "Other (Mk Edit)", "Beta", "Other - Single", track=1, value=0.12)
    for i in (1, 2, 3):
        make_song(root / "Alb" / f"t{i}.flac", f"Track {i}", "Gamma", "Alb", track=i, value=0.2 + i / 100)
    make_song(root / "Alb" / "t4.flac", "Track 1 (Zed Remix)", "Gamma", "Alb", track=4, value=0.3)   # remix on an album
    make_song(root / "Rmx" / "r.flac", "Solo (Zed Remix)", "Delta", "Delta Remixes", track=1, value=0.4)
    return root


def rels(res, dest):
    return sorted(str(Path(x.path).relative_to(dest)).replace(os.sep, "/") for x in res.added)


def test_import_organises_single_remixes(incoming):
    dest = paths.default_music_dir()
    res = importer.run(importer.scan([str(incoming)]), "copy", dest, remix_dir="Remix")
    assert rels(res, dest) == [
        "Avicii/Remix/Song (Dua Remix).flac", "Beta/Remix/01 Other (Mk Edit).flac",
        "Delta/Delta Remixes/01 Solo (Zed Remix).flac", "Gamma/Alb/01 Track 1.flac", "Gamma/Alb/02 Track 2.flac",
        "Gamma/Alb/03 Track 3.flac", "Gamma/Alb/04 Track 1 (Zed Remix).flac"]


def test_setting_off_keeps_the_old_layout(incoming):
    dest = paths.default_music_dir()
    res = importer.run(importer.scan([str(incoming)]), "copy", dest, remix_dir=None)
    assert "Avicii feat. Aloe Blacc/Unknown Album/Song (Dua Remix).flac" in rels(res, dest)
    assert not any("/Remix/" in r for r in rels(res, dest))
    assert importer.run(importer.scan([str(incoming)]), "copy", dest).added          # the default argument is off too


def test_custom_folder_name_and_other_layouts(incoming):
    dest = paths.default_music_dir()
    res = importer.run(importer.scan([str(incoming / "sc")]), "copy", dest, "artist_album", remix_dir="Bootlegs")
    assert rels(res, dest) == ["Avicii/Bootlegs/Song (Dua Remix).flac", "Beta/Bootlegs/Other (Mk Edit).flac"]


def test_name_collisions_keep_both(tmp_path):
    root = tmp_path / "in"
    make_song(root / "1" / "a.flac", "Song (Dua Remix)", "Avicii", "", value=0.1)
    make_song(root / "2" / "a.flac", "Song (Dua Remix)", "Avicii", "", value=0.2)        # same name, other audio
    dest = paths.default_music_dir()
    res = importer.run(importer.scan([str(root)]), "copy", dest, "artist_album", "import", remix_dir="Remix")
    assert rels(res, dest) == ["Avicii/Remix/Song (Dua Remix) (2).flac", "Avicii/Remix/Song (Dua Remix).flac"]


# ---- Tidy single remixes: the plan -------------------------------------------------------------------------------------
def library(tmp_path):
    root = tmp_path / "Music"
    rows = {
        "a": make_song(root / "Avicii" / "Unknown Album" / "Song (Dua Remix).flac", "Song (Dua Remix)", "Avicii", "",
                       value=0.1),
        "b": make_song(root / "misc" / "b.flac", "Other (Mk Edit)", "Beta", "Other", track=1, value=0.2),
        "alb": make_song(root / "Gamma" / "Alb" / "01 T.flac", "T (Zed Remix)", "Gamma", "Alb", track=1, value=0.3),
        "alb2": make_song(root / "Gamma" / "Alb" / "02 U.flac", "U", "Gamma", "Alb", track=2, value=0.31),
        "deck": make_song(root / "d" / "d.flac", "D (Q Remix)", "Dee", "", value=0.4),
        "out": make_song(tmp_path / "elsewhere" / "o.flac", "O (Q Remix)", "Oh", "", value=0.5),
        "done": make_song(root / "Eve" / "Remix" / "E (Q Remix).flac", "E (Q Remix)", "Eve", "", value=0.6),
        "plain": make_song(root / "Plain" / "Plain" / "P.flac", "P", "Plain", "Plain", value=0.7),
    }
    ts = {"a": T(rows["a"], "Song (Dua Remix)", "Avicii"), "b": T(rows["b"], "Other (Mk Edit)", "Beta", "Other", track_number=1),
          "alb": T(rows["alb"], "T (Zed Remix)", "Gamma", "Alb", track_number=1),
          "alb2": T(rows["alb2"], "U", "Gamma", "Alb", track_number=2),
          "deck": T(rows["deck"], "D (Q Remix)", "Dee"), "out": T(rows["out"], "O (Q Remix)", "Oh"),
          "done": T(rows["done"], "E (Q Remix)", "Eve"), "plain": T(rows["plain"], "P", "Plain", "Plain")}
    return root, rows, ts


def test_tidy_plan_lists_only_single_remixes(tmp_path):
    root, rows, ts = library(tmp_path)
    p = organise.plan(list(ts.values()), str(root), "artist_album_track", {path_key(str(rows["deck"]))},
                      remix_dir="Remix", only_remix=True)
    assert [(Path(m.src).name, os.path.relpath(m.dst, root)) for m in p.moves] == [
        ("Song (Dua Remix).flac", os.path.join("Avicii", "Remix", "Song (Dua Remix).flac")),
        ("b.flac", os.path.join("Beta", "Remix", "01 Other (Mk Edit).flac")),           # b: only track of "Other"
        ("d.flac", os.path.join("Dee", "Remix", "D (Q Remix).flac"))]                   # a moum deck song moves too
    assert [m.deck for m in p.moves] == [False, False, True] and p.deck_moves == 1
    assert p.in_place == 1                                                                # Eve/Remix already there
    assert {k: len(x) for k, x in p.skipped.items()} == {"outside": 1}                  # and says why
    assert organise.plan(list(ts.values()), str(root), "artist_album_track", set(), remix_dir=None,
                         only_remix=True).moves == []


def test_plain_organise_also_uses_the_rule_and_off_does_not(tmp_path):
    root, rows, ts = library(tmp_path)
    keep = [ts["a"]]
    on = organise.plan(keep, str(root), "artist_album_track", set(), remix_dir="Remix")
    assert on.in_place == 0 and on.moves[0].dst.endswith(os.path.join("Avicii", "Remix", "Song (Dua Remix).flac"))
    off = organise.plan(keep, str(root), "artist_album_track", set(), remix_dir=None)
    assert off.in_place == 1                                                              # the old layout


def test_plan_collision_never_overwrites(tmp_path):
    root = tmp_path / "Music"
    a = make_song(root / "x" / "a.flac", "Song (Dua Remix)", "Avicii", "", value=0.1)
    other = make_song(root / "Avicii" / "Remix" / "Song (Dua Remix).flac", "Other", "Q", "Q", value=0.9)
    p = organise.plan([T(a, "Song (Dua Remix)", "Avicii")], str(root), "artist_album", set(), remix_dir="Remix",
                      only_remix=True)
    assert Path(p.moves[0].dst).name == "Song (Dua Remix) (2).flac"
    done, failed = organise.apply(p.moves)
    assert len(done) == 1 and not failed and other.is_file() and sha(other) != sha(done[0][1])


def test_apply_cancel_stops_before_the_next_file(tmp_path):
    root = tmp_path / "Music"
    fs = [make_song(root / "x" / f"{i}.flac", f"S{i} (Dua Remix)", "Avicii", "", value=0.1 * i) for i in (1, 2, 3)]
    p = organise.plan([T(f, f"S{i} (Dua Remix)", "Avicii") for i, f in enumerate(fs, 1)], str(root), "artist_album",
                      set(), remix_dir="Remix", only_remix=True)
    steps = []
    done, failed = organise.apply(p.moves, lambda: len(steps) >= 1, lambda i, n: steps.append(i))
    assert len(done) == 1 and sum(f.exists() for f in fs) == 2


# ---- Tidy single remixes in the window ----------------------------------------------------------------------------------
def make_win(qtbot, tmp_path, deck_db_path):
    deck_file = make_song(tmp_path / "deck_music" / "k.flac", "K (Q Remix)", "Kay", "", value=0.8)
    make_deck_db(deck_db_path, [{"rel_path": str(deck_file), "title": "K (Q Remix)", "artist": "Kay", "album": "",
                                 "duration_sec": 1.0}])
    root = paths.default_music_dir()
    a = make_song(root / "loose" / "a.flac", "Song (Dua Remix)", "Avicii", "", value=0.11)
    b = make_song(root / "loose" / "b.flac", "Other (Mk Edit)", "Beta", "", value=0.12)
    c = make_song(root / "loose" / "c.flac", "Plain Song", "Beta", "Plain", track=1, value=0.13)
    win = build(qtbot)
    win.pdb.add_library([LibRow(path=str(a), title="Song (Dua Remix)", artist="Avicii"),
                         LibRow(path=str(b), title="Other (Mk Edit)", artist="Beta"),
                         LibRow(path=str(c), title="Plain Song", artist="Beta", album="Plain", track_number=1)])
    win._own_changed()
    return win, root, a, b, c, deck_file


def test_tidy_in_the_window_preview_move_relocate_and_undo(qtbot, tmp_path, deck_db_path):
    win, root, a, b, c, deck_file = make_win(qtbot, tmp_path, deck_db_path)
    deck_before = sha(deck_db_path)
    win.open_tidy_remixes()
    win.wait_jobs()
    panel = win.overlay.panel
    assert len(panel.plan.moves) == 2 and panel.move_btn.isEnabled()
    assert a.is_file() and b.is_file()                                                    # nothing moved yet
    panel.grab()
    panel.move_btn.click()
    win.wait_jobs()
    na, nb = root / "Avicii" / "Remix" / "Song (Dua Remix).flac", root / "Beta" / "Remix" / "Other (Mk Edit).flac"
    assert na.is_file() and nb.is_file() and not a.exists() and not b.exists() and c.is_file()
    assert win.overlay is None
    assert {r.path for r in win.pdb.library_rows()} == {str(na), str(nb), str(c)}
    assert sorted(win.pdb.pending_moves()) == sorted([(str(a), str(na)), (str(b), str(nb))])   # moum deck relinks
    assert sha(deck_db_path) == deck_before and deck_file.is_file()                       # deck's DB is never written
    win.toast.button("Undo").click()
    assert a.is_file() and b.is_file() and not na.exists()
    assert {r.path for r in win.pdb.library_rows()} == {str(a), str(b), str(c)}
    assert win.pdb.pending_moves() == []                                                  # the move request is gone


def test_tidy_moves_nothing_for_files_outside_the_library_folder(qtbot, tmp_path, deck_db_path):
    win, root, a, b, c, deck_file = make_win(qtbot, tmp_path, deck_db_path)
    out = make_song(tmp_path / "elsewhere" / "o.flac", "O (Q Remix)", "Oh", "", value=0.5)
    win.pdb.add_library([LibRow(path=str(out), title="O (Q Remix)", artist="Oh")])
    win._own_changed()
    win.open_tidy_remixes()
    win.wait_jobs()
    panel = win.overlay.panel
    assert {Path(m.src).name for m in panel.plan.moves} == {"a.flac", "b.flac"}
    assert panel.plan.skipped.get("outside") == [str(out)]
    panel.move_btn.click()
    win.wait_jobs()
    assert out.is_file()


def test_tidy_cancel_while_moving_keeps_what_was_moved(qtbot, tmp_path, deck_db_path, monkeypatch):
    win, root, a, b, c, deck_file = make_win(qtbot, tmp_path, deck_db_path)
    real = organise.apply
    seen = []

    def spy(moves, cancel=None, progress=None):
        import threading
        seen.append(threading.current_thread())
        n = []
        return real(moves, lambda: len(n) >= 1, lambda i, t: n.append(i))               # Cancel after the first file

    monkeypatch.setattr(organise, "apply", spy)
    win.open_tidy_remixes()
    win.wait_jobs()
    win.overlay.panel.move_btn.click()
    win.wait_jobs()
    import threading
    assert seen and seen[0] is not threading.current_thread()                            # on a worker thread
    assert (a.exists(), b.exists()).count(False) == 1                                     # one moved, one left
    moved = {r.path for r in win.pdb.library_rows()}
    assert len(moved) == 3 and (str(a) in moved) != (str(b) in moved)                     # player.db follows


def test_tidy_cancel_while_planning(qtbot, tmp_path, deck_db_path):
    win, root, a, b, c, deck_file = make_win(qtbot, tmp_path, deck_db_path)
    job = win.open_tidy_remixes()
    job.cancel.set()
    win.wait_jobs()
    assert win.overlay is None and a.is_file() and b.is_file()


def test_nothing_to_tidy(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.open_tidy_remixes()
    win.wait_jobs()
    assert win.overlay is None


# ---- Japanese ------------------------------------------------------------------------------------------------------------
def test_japanese_strings(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [])
    i18n.set_language("ja")
    try:
        assert i18n.tr("Put single remixes in Artist/Remix") == "公式でない単体リミックスを『アーティスト/Remix』フォルダーにまとめる"
        assert i18n.tr("Tidy single remixes…") == "単体リミックスを整理…"
        for s in ("Remix folder name", "Looking for single remixes…", "No single remixes need to be moved.",
                  "Moving the files…", "Tidy single remixes"):
            assert i18n.tr(s) != s
        win = build(qtbot)
        win.open_settings("library")
        QApplication.processEvents()
        panel = win._settings_win.panel
        texts = " ".join(w.text() for w in panel.findChildren(QLabel))
        assert "リミックス" in texts
        win._settings_win.close()
        assert i18n.missing() == set()
    finally:
        i18n.set_language("en")


# ---- review follow-ups ------------------------------------------------------------------------------------------------
def test_various_artists_album_is_a_compilation_and_known_albums_count(tmp_path):
    root = tmp_path / "in"
    make_song(root / "v.flac", "Song (Dua Remix)", "Avicii", "Club Hits", album_artist="Various Artists", value=0.1)
    make_song(root / "w.flac", "Other (Mk Edit)", "Beta", "Old Album", value=0.2)
    dest = paths.default_music_dir()
    res = importer.run(importer.scan([str(root)]), "copy", dest, remix_dir="Remix")
    got = rels(res, dest)
    assert not any("/Remix/" in r for r in got if "Avicii" in r or "Various" in r)         # compilation: kept
    assert "Beta/Remix/Other (Mk Edit).flac" in got                                       # only one of its album
    dest2 = tmp_path / "Lib2"
    known = importer.album_counts([T("x", album="Old Album"), T("y", album="Old Album")])
    res2 = importer.run(importer.scan([str(root / "w.flac")]), "copy", dest2, remix_dir="Remix", known_albums=known)
    assert rels(res2, dest2) == ["Beta/Old Album/Other (Mk Edit).flac"]                   # the library has more of it


def test_only_remix_plan_keeps_the_remix_decision(tmp_path):
    root = tmp_path / "Music"
    f = make_song(root / "x" / "a.flac", "Song (Dua Remix)", "Avicii", "Solo", value=0.1)
    p = organise.plan([T(f, "Song (Dua Remix)", "Avicii", "Solo")], str(root), "artist_album", set(),
                      remix_dir="Remix", only_remix=True)
    assert [os.path.relpath(m.dst, root) for m in p.moves] == [os.path.join("Avicii", "Remix", "Song (Dua Remix).flac")]


def test_apply_returns_what_moved_when_a_move_fails(tmp_path, monkeypatch):
    root = tmp_path / "Music"
    fs = [make_song(root / "x" / f"{i}.flac", f"S{i} (Dua Remix)", "Avicii", "", value=0.1 * i) for i in (1, 2)]
    p = organise.plan([T(f, f"S{i} (Dua Remix)", "Avicii") for i, f in enumerate(fs, 1)], str(root), "artist_album",
                      set(), remix_dir="Remix", only_remix=True)
    real, n = organise.shutil.move, []

    def flaky(a, b):
        n.append(1)
        if len(n) == 2:
            raise RuntimeError("boom")
        return real(a, b)

    monkeypatch.setattr(organise.shutil, "move", flaky)
    done, failed = organise.apply(p.moves)
    assert len(done) == 1 and len(failed) == 1
