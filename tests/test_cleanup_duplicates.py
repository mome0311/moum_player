"""Edit › Find duplicates…: identical files and the same song in another file are grouped; the
suggested keeper is moum deck's / the better format; Hide = player override (Undo); the Recycle
Bin option only takes the player's own songs. tmp data only; deck's DB is never written."""
import hashlib
import shutil

from PySide6.QtWidgets import QApplication

from moum_player.library import duplicates as dup
from moum_player.library.models import Track
from moum_player.library.player_db import LibRow
from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build


def _t(i, path, title, artist, dur=1.0, own=False, fmt=""):
    return Track(id=i, path=str(path), title=title, artist=artist, duration=dur, own=own,
                 file_format=fmt or str(path).rsplit(".", 1)[-1])


def test_find_groups_identical_files_and_same_song(tmp_path):
    a = make_song(tmp_path / "a" / "Song.flac", "Song", "Artist", value=0.11)
    b = tmp_path / "b" / "Song copy.flac"
    b.parent.mkdir()
    shutil.copy2(a, b)
    w = make_song(tmp_path / "c" / "Song.wav", "Song", "artist", value=0.2)          # same song, other format
    other = make_song(tmp_path / "d.flac", "Other", "Artist", value=0.3)
    far = make_song(tmp_path / "e.flac", "Song", "Artist", value=0.4, seconds=5.0)     # same name, other length
    tracks = [_t(1, a, "Song", "Artist"), _t(2, b, "Song", "Artist", own=True),
              _t(3, w, "Song", "ＡＲＴＩＳＴ "), _t(4, other, "Other", "Artist"), _t(5, far, "Song", "Artist", 5.0),
              _t(6, tmp_path / "gone.flac", "Song", "Artist")]
    groups = dup.find(tracks)
    kinds = sorted((g.kind, sorted(t.id for t in g.tracks)) for g in groups)
    assert kinds == [(dup.SAME_FILE, [1, 2]), (dup.SAME_SONG, [1, 3])]       # the copy (2) is listed once
    same_file = next(g for g in groups if g.kind == dup.SAME_FILE)
    assert same_file.keep.id == 1                      # deck's song before the player's own copy
    same_song = next(g for g in groups if g.kind == dup.SAME_SONG)
    assert same_song.keep.id == 1 and same_song.tracks[-1].id == 3      # flac before wav


def test_norm_ignores_width_case_spaces_punctuation():
    assert dup.norm("Ｐｏｒｔｅｒ　Robinson!") == dup.norm("porter robinson") == "porterrobinson"


def _lib(tmp_path, deck_db_path):
    m = tmp_path / "m"
    a = make_song(m / "A" / "01 Song.flac", "Song", "Artist", "Alb", track=1, value=0.11)
    b = make_song(m / "A" / "02 Song.wav", "Song", "Artist", "Alb", track=1, value=0.2)
    c = make_song(m / "A" / "03 Other.flac", "Other", "Artist", "Alb", track=2, value=0.3)
    rows = [{"rel_path": str(p), "title": t, "artist": "Artist", "album": "Alb", "duration_sec": 1.0,
             "file_format": p.suffix[1:]} for p, t in ((a, "Song"), (b, "Song"), (c, "Other"))]
    make_deck_db(deck_db_path, rows)
    return a, b, c


def test_hide_with_undo_and_deck_untouched(qtbot, tmp_path, deck_db_path):
    a, b, _c = _lib(tmp_path, deck_db_path)
    before = hashlib.sha256(deck_db_path.read_bytes()).hexdigest()
    win = build(qtbot)
    win.open_duplicates()
    win.wait_jobs()
    panel = win.overlay.panel
    assert len(panel.groups) == 1 and [r.check.isChecked() for r in panel.rows] == [False, True]
    assert panel.action_btn.text() == "Hide 1" and panel.action_btn.isEnabled()
    assert panel.rows[1].track.path == str(b)
    panel.action_btn.click()
    QApplication.processEvents()
    assert win.overlay is None
    assert str(b) not in {t.path for t in win.cache.tracks} and str(a) in {t.path for t in win.cache.tracks}
    assert win.toast.isVisible()
    win.undo_remove([t for t in win._deck_tracks if t.path == str(b)])
    assert str(b) in {t.path for t in win.cache.tracks}
    assert b.is_file() and hashlib.sha256(deck_db_path.read_bytes()).hexdigest() == before


def test_recycle_only_takes_the_players_own_songs(qtbot, tmp_path, deck_db_path, monkeypatch):
    a, _b, _c = _lib(tmp_path, deck_db_path)
    own = tmp_path / "own" / "Song copy.flac"
    own.parent.mkdir()
    shutil.copy2(a, own)
    binned = []
    import moum_player.platform.recycle as rec

    monkeypatch.setattr(rec, "recycle", lambda paths: (binned.extend(paths) or list(paths), []))
    win = build(qtbot)
    win.pdb.add_library([LibRow(path=str(own), title="Song", artist="Artist", album="Alb", duration=1.0,
                                file_format="flac", mode="copy")])
    win._own_changed()
    win.open_duplicates()
    win.wait_jobs()
    panel = win.overlay.panel
    for r in panel.rows:                               # hide everything except the first file
        r.check.setChecked(r.track.path != str(a))
    panel.recycle.setChecked(True)
    hidden = panel.picks()
    assert {t.own for t in hidden} == {True, False}
    panel.action_btn.click()
    QApplication.processEvents()
    assert binned == [str(own)]                        # deck's files never go to the bin
    assert str(own) not in {r.path for r in win.pdb.library_rows()}
    shown = {t.path for t in win.cache.tracks}
    assert str(a) in shown and not ({t.path for t in hidden} & shown)


def test_nothing_found_says_so(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [{"rel_path": str(make_song(tmp_path / "x.flac", "X", "Y")), "title": "X",
                                 "artist": "Y", "duration_sec": 1.0}])
    win = build(qtbot)
    win.open_duplicates()
    win.wait_jobs()
    assert win.overlay is None and win.toast.isVisible()
