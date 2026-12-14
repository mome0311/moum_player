"""Edit › Find missing files…: songs of the player's own library whose file moved are found again by
name (and size) in a folder the user picks, or located by hand; Relink keeps the song's edits,
added date and play count. tmp data only."""
import shutil

from PySide6.QtWidgets import QApplication, QFileDialog

from moum_player.library import relink
from moum_player.library.player_db import LibRow, Override, path_key
from p2_helpers import make_song
from synth import make_deck_db
from test_p2_ui import build


def _row(path, title, size=None):
    return LibRow(path=str(path), title=title, artist="Neon Coast", album="Night Drive", duration=1.0,
                  file_format="flac", size=size, mode="link", missing=True)


def test_propose_by_name_then_size(tmp_path):
    src = make_song(tmp_path / "s" / "03 Exit.flac", "Exit", "Neon Coast", value=0.2)
    size = src.stat().st_size
    found = tmp_path / "moved" / "deep" / "03 Exit.flac"
    found.parent.mkdir(parents=True)
    shutil.move(src, found)
    renamed = make_song(tmp_path / "moved" / "track four.flac", "Four", "Neon Coast", value=0.3)
    gone = tmp_path / "old" / "04 Four.flac"
    rows = [_row(tmp_path / "old" / "03 Exit.flac", "Exit", size), _row(gone, "Four", renamed.stat().st_size),
            _row(tmp_path / "old" / "05 None.flac", "None", 1)]
    props = relink.propose(rows, str(tmp_path / "moved"))
    assert [(p.new_path, p.how) for p in props] == [(str(found), "name"), (str(renamed), "size"), (None, "")]
    assert relink.propose(rows, str(tmp_path / "moved"), taken={path_key(found)})[0].new_path != str(found)
    here, lost = _row(found, "x"), _row(gone, "y")
    here.missing = lost.missing = False                       # lost: not marked yet, but its file is gone
    assert relink.missing_rows([here, lost]) == [lost]


def test_relink_panel_search_and_apply_keeps_song_data(qtbot, tmp_path, deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, [])
    old = tmp_path / "old_music" / "03 Exit.flac"
    new = make_song(tmp_path / "moved_files" / "03 Exit.flac", "Exit", "Neon Coast", value=0.2)
    win = build(qtbot)
    win.pdb.add_library([_row(old, "Exit", new.stat().st_size)])
    added = win.pdb.library_rows()[0].added_at
    win.pdb.save_overrides([Override(path=str(old), source="bandcamp")])
    win.pdb.record_play(str(old))
    win._ov = win.pdb.load_overrides()
    win._own_changed()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path / "moved_files"))
    win.open_relink()
    panel = win.overlay.panel
    assert len(panel.rows) == 1 and panel.found() == 0 and not panel.action_btn.isEnabled()
    panel.search_btn.click()
    assert panel.found() == 1 and panel.action_btn.text() == "Relink 1"
    panel.action_btn.click()
    QApplication.processEvents()
    assert win.overlay is None
    r = win.pdb.library_rows()[0]
    assert r.path == str(new) and not r.missing and r.added_at == added
    assert win.pdb.load_overrides()[path_key(new)].source == "bandcamp"
    assert win.pdb.play_state(str(new))[1] == 1
    t = next(t for t in win.cache.tracks if t.title == "Exit")
    assert t.path == str(new) and t.source == "bandcamp" and not t.missing


def test_locate_by_hand(qtbot, tmp_path, deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, [])
    old = tmp_path / "gone" / "x.flac"
    new = make_song(tmp_path / "elsewhere" / "renamed.flac", "X", "Y")
    win = build(qtbot)
    win.pdb.add_library([_row(old, "X")])
    win._own_changed()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(new), ""))
    win.open_relink()
    panel = win.overlay.panel
    panel.rows[0].locate_btn.click()
    assert panel.moves() == [(str(old), str(new))]


def test_no_missing_files_says_so(qtbot, tmp_path, deck_db_path):
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    assert win.open_relink() is None and win.overlay is None and win.toast.isVisible()
