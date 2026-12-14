"""Organise files: the player's own songs inside the library folder are moved to the folder layout of
their tags; moum deck's songs, songs outside the folder, missing files and the playing song are left
alone; nothing is overwritten; player.db follows (relocate) and Undo moves them back; empty folders go.
Offscreen Qt, tmp data only."""
import os
from pathlib import Path

from moum_player import paths
from moum_player.library import organise
from moum_player.library.player_db import LibRow, Override, path_key
from p2_helpers import make_song, sha
from synth import make_deck_db
from test_p2_ui import build


class T:
    def __init__(self, path, title="", artist="", album="", album_artist="", track_number=None, disc_number=None):
        self.path, self.title, self.artist, self.album = str(path), title, artist, album
        self.album_artist, self.track_number, self.disc_number = album_artist, track_number, disc_number


def test_plan_apply_undo_and_empty_folders(tmp_path):
    root = tmp_path / "Music"
    a = make_song(root / "misc" / "x1.flac", "Lifelines", "Porter Robinson", "Nurture", track=1)
    b = make_song(root / "misc" / "deep" / "x2.flac", "Look at the Sky", "Porter Robinson", "Nurture", track=2)
    ok = make_song(root / "Solo" / "Single" / "03 Fine.flac", "Fine", "Solo", "Single", track=3)
    deck = make_song(root / "dk" / "d.flac", "Deck", "Deck", "Deck", track=1)
    out = make_song(tmp_path / "elsewhere" / "o.flac", "Out", "Out", "Out", track=1)
    gone = root / "gone.flac"
    playing = make_song(root / "play" / "p.flac", "Now", "Now", "Now", track=1)
    ts = [T(a, "Lifelines", "Porter Robinson", "Nurture", track_number=1),
          T(b, "Look at the Sky", "Porter Robinson", "Nurture", track_number=2),
          T(ok, "Fine", "Solo", "Single", track_number=3),
          T(deck, "Deck", "Deck", "Deck", track_number=1), T(out, "Out", "Out", "Out", track_number=1),
          T(gone, "Gone", "Gone", "Gone"), T(playing, "Now", "Now", "Now", track_number=1)]
    p = organise.plan(ts, str(root), "artist_album_track", {path_key(str(deck))}, playing=str(playing))
    assert [(Path(m.src).name, os.path.relpath(m.dst, root), m.deck) for m in p.moves] == [
        ("x1.flac", os.path.join("Porter Robinson", "Nurture", "01 Lifelines.flac"), False),
        ("x2.flac", os.path.join("Porter Robinson", "Nurture", "02 Look at the Sky.flac"), False),
        ("d.flac", os.path.join("Deck", "Deck", "01 Deck.flac"), True)]      # a moum deck song inside the folder moves too
    assert p.deck_moves == 1 and p.in_place == 1
    assert {k: len(v) for k, v in p.skipped.items()} == {"outside": 1, "missing": 1, "playing": 1}
    digest = sha(a)
    done, failed = organise.apply(p.moves)
    assert len(done) == 3 and not failed and not a.exists()
    assert sha(root / "Porter Robinson" / "Nurture" / "01 Lifelines.flac") == digest
    assert organise.remove_empty_dirs([s for s, _d in done], str(root)) == 3   # misc/deep, misc and dk
    assert not (root / "misc").exists() and root.is_dir()
    back = organise.undo(done)
    assert len(back) == 3 and a.exists() and b.exists() and sha(a) == digest


def test_never_overwrites_and_identical_target_is_skipped(tmp_path):
    root = tmp_path / "Music"
    a = make_song(root / "in" / "a.flac", "Song", "Art", "Alb", track=1, value=0.1)
    other = make_song(root / "Art" / "Alb" / "01 Song.flac", "Other", "X", "Y", value=0.3)    # different file there
    p = organise.plan([T(a, "Song", "Art", "Alb", track_number=1)], str(root), "artist_album_track", set())
    assert Path(p.moves[0].dst).name == "01 Song (2).flac"
    twin = root / "in2" / "a.flac"
    twin.parent.mkdir(parents=True)
    twin.write_bytes(other.read_bytes())
    p2 = organise.plan([T(twin, "Song", "Art", "Alb", track_number=1)], str(root), "artist_album_track", set())
    assert not p2.moves and p2.skipped == {"identical": [str(twin)]}


def test_organise_in_the_window_relocates_player_db_and_undo(qtbot, tmp_path, deck_db_path):
    deck_file = make_song(tmp_path / "deck_music" / "k.flac", "Known", "Deck Artist", "Deck Album", track=1)
    make_deck_db(deck_db_path, [{"rel_path": str(deck_file), "title": "Known", "artist": "Deck Artist",
                                 "album": "Deck Album", "duration_sec": 1.0}])
    root = paths.default_music_dir()
    s1 = make_song(root / "loose" / "a.flac", "Alpha", "Band", "Record", track=1, value=0.11)
    s2 = make_song(root / "loose" / "b.flac", "Beta", "Band", "Record", track=2, value=0.12)
    win = build(qtbot)
    win.pdb.add_library([LibRow(path=str(s1), title="Alpha", artist="Band", album="Record", track_number=1),
                         LibRow(path=str(s2), title="Beta", artist="Band", album="Record", track_number=2)])
    win.pdb.save_overrides([Override(path=str(s2), source="bandcamp", title="Beta (Edit)")])
    win._ov = win.pdb.load_overrides()
    win.pdb.record_play(str(s1))
    win._own_changed()
    deck_before = sha(deck_db_path)
    p = _preview(win)
    assert p is not None and len(p.plan.moves) == 2 and p.move_btn.isEnabled()
    p.grab()
    p.move_btn.click()
    assert win.overlay is None
    new1 = root / "Band" / "Record" / "01 Alpha.flac"
    new2 = root / "Band" / "Record" / "02 Beta (Edit).flac"          # the edited title names the file
    assert new1.is_file() and new2.is_file() and not (root / "loose").exists()
    own = {r.path for r in win.pdb.library_rows()}
    assert own == {str(new1), str(new2)}
    ov = win.pdb.load_overrides()[path_key(str(new2))]
    assert ov.source == "bandcamp" and ov.title == "Beta (Edit)"      # edits follow the file
    assert win.pdb.play_state(str(new1))[1] == 1                      # so does the play count
    assert {t.path for t in win.cache.tracks if t.own} == {str(new1), str(new2)}
    assert sha(deck_db_path) == deck_before and deck_file.is_file()
    win.toast.button("Undo").click()
    assert s1.is_file() and s2.is_file() and not new1.exists() and not (root / "Band").exists()
    assert {r.path for r in win.pdb.library_rows()} == {str(s1), str(s2)}


def test_nothing_to_organise_shows_a_toast(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    assert _preview(win) is None and win.overlay is None


def test_artist_spellings_of_one_album_share_one_folder(tmp_path):
    root = tmp_path / "Music"
    a = make_song(root / "in" / "a.flac", "One", "Porter Robinson", "Nurture", track=1, value=0.1)
    b = make_song(root / "in" / "b.flac", "Two", "Ｐｏｒｔｅｒ　Ｒｏｂｉｎｓｏｎ", "Nurture", track=2, value=0.2)
    c = make_song(root / "in" / "c.flac", "Three", "Porter Robinson feat. X", "Nurture", track=3, value=0.3)
    d = make_song(root / "in" / "d.flac", "Comp", "Someone", "Mix", track=1, value=0.4)
    e = make_song(root / "in" / "e.flac", "Comp 2", "Another", "Mix", track=2, value=0.5)
    ts = [T(a, "One", "Porter Robinson", "Nurture", track_number=1),
          T(b, "Two", "Ｐｏｒｔｅｒ　Ｒｏｂｉｎｓｏｎ", "Nurture", track_number=2),
          T(c, "Three", "Porter Robinson feat. X", "Nurture", track_number=3),
          T(d, "Comp", "Someone", "Mix", track_number=1), T(e, "Comp 2", "Another", "Mix", track_number=2)]
    p = organise.plan(ts, str(root), "artist_album_track", set())
    folders = {os.path.dirname(os.path.relpath(m.dst, root)) for m in p.moves}
    assert folders == {os.path.join("Porter Robinson", "Nurture"), os.path.join("Various Artists", "Mix")}


def _preview(win):
    """Edit › Organise files…: the plan is made on a worker thread; the preview panel (None when nothing opened)."""
    win.open_organise()
    win.wait_jobs()
    ov = win.overlay
    return ov.panel if ov is not None and hasattr(ov.panel, "move_btn") else None
