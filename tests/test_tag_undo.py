"""Undo tag writes also puts the player's own values back (overrides, replacement cover, own songs' library rows).
Everything on copies in pytest tmp; moum deck's database is only read."""
from __future__ import annotations

import pytest
from PySide6.QtWidgets import QLabel

pytest.importorskip("mutagen")

from moum_player.library import overrides  # noqa: E402
from moum_player.library import tag_writer as tw  # noqa: E402
from moum_player.library.player_db import LibRow  # noqa: E402
from test_tag_writer import PNG  # noqa: E402
from test_ui_u2 import build, lib, sha, track  # noqa: E402,F401
from synth import write_audio  # noqa: E402


def _log(win):
    return tw.log_path_for(win.pdb.path)


def _fix(win, t, **vals):
    """A player override (what the edit dialog stores)."""
    assert win.apply_garbled_fixes([(t, vals)])


def _synced(win, t):
    """Make the file carry what the library shows (no log), so that a later difference is the test's own."""
    tw.write_tags(t.path, tw.values_from_track(t))


def _undo(win, index=0):
    u = win.open_undo_tags()
    u.batch_chosen.emit(index)
    win.wait_jobs()
    assert u.state == "preview"
    preview = [x.text() for x in u.body.findChildren(QLabel)]
    u.restore_btn.click()
    win.wait_jobs()
    assert u.state == "result"
    texts = [x.text() for x in u.body.findChildren(QLabel)]
    u.cancel_btn.click()
    return u, preview, texts


def _by_path(win, path):
    return next(t for t in win.cache.tracks if t.path == path)


def test_deck_song_override_reverted_and_nothing_left_to_write(qtbot, lib, deck_db_path):
    deck_before = sha(deck_db_path)
    win = build(qtbot)
    t = track(win, "Song 2")
    _synced(win, t)
    _fix(win, t, title="Edited Title")
    t = track(win, "Edited Title")
    res = tw.write_files([(t.path, tw.values_from_track(t), None)], _log(win))
    assert res.written == [t.path] and tw.read_tags(t.path)["title"] == "Edited Title"
    assert win._ov[win._key(t)].title == "Edited Title"
    _u, preview, texts = _undo(win)
    assert any("Library:" in x and "Title" in x for x in preview)             # file + library per row
    assert tw.read_tags(t.path)["title"] == "Song 2"
    t = _by_path(win, t.path)
    assert t.title == "Song 2" and win._key(t) not in win._ov                  # equal to deck's: not an override
    assert tw.diff_for_track(t) == {}                                           # nothing to write again
    assert any("set back" in x or "back too" in x for x in texts)
    assert sha(deck_db_path) == deck_before


def test_own_song_row_reverted(qtbot, lib, tmp_path, deck_db_path):
    win = build(qtbot)
    (tmp_path / "own").mkdir()
    f = write_audio(tmp_path / "own" / "own.wav", 8000, 8000, value=0.05, subtype="PCM_16")
    tw.write_tags(f, {"title": "Old Title", "artist": "Old Artist"})
    win.pdb.add_library([LibRow(path=str(f), title="Old Title", artist="Old Artist", file_format="wav", duration=1.0)])
    win._own_changed()
    # the file gets new tags, a rescan then reads them into the library row
    tw.write_files([(str(f), {"title": "New Title", "artist": "New Artist"}, None)], _log(win))
    win.pdb.add_library([LibRow(path=str(f), title="New Title", artist="New Artist", file_format="wav", duration=1.0)])
    win._own_changed()
    assert _by_path(win, str(f)).title == "New Title"
    _undo(win)
    t = _by_path(win, str(f))
    assert (t.title, t.artist) == ("Old Title", "Old Artist")
    row = next(r for r in win.pdb.library_rows() if r.path == str(f))
    assert (row.title, row.artist) == ("Old Title", "Old Artist")
    assert tw.diff_for_track(t) == {}


def test_value_edited_since_is_kept_and_reported(qtbot, lib, deck_db_path):
    win = build(qtbot)
    t = track(win, "Song 2")
    _synced(win, t)
    _fix(win, t, title="Written Title", album="Written Album")
    t = track(win, "Written Title")
    tw.write_files([(t.path, {"title": "Written Title", "album": "Written Album"}, None)], _log(win))
    _fix(win, t, title="Edited Again")                                          # after the write
    u, preview, texts = _undo(win)
    assert any("kept" in x and "Title" in x for x in preview)
    assert tw.read_tags(t.path)["title"] == "Song 2" and tw.read_tags(t.path)["album"] == "First Album"
    t = _by_path(win, t.path)
    assert t.title == "Edited Again"                                            # kept
    assert t.album == "First Album"                                             # the untouched one went back
    assert any("Kept in moum player" in x for x in texts)


def test_skipped_file_leaves_library_untouched(qtbot, lib, deck_db_path):
    win = build(qtbot)
    t = track(win, "Song 2")
    t3 = track(win, "Song 3")
    for x in (t, t3):
        _synced(win, x)
    _fix(win, t, title="Written Title")
    _fix(win, t3, title="Written Three")
    t, t3 = track(win, "Written Title"), track(win, "Written Three")
    tw.write_files([(t.path, {"title": "Written Title"}, None), (t3.path, {"title": "Written Three"}, None)],
                   _log(win))
    tw.write_tags(t.path, {"title": "Someone Else"})                            # this file changed after our write
    _undo(win)
    assert tw.read_tags(t.path)["title"] == "Someone Else"                      # skipped
    assert win._ov[win._key(t)].title == "Written Title"                        # the player keeps its value
    assert _by_path(win, t.path).title == "Written Title"
    assert tw.read_tags(t3.path)["title"] == "Song 3"                           # the other one was restored
    assert _by_path(win, t3.path).title == "Song 3" and win._key(t3) not in win._ov


def test_analysed_bpm_of_own_row_is_not_reverted():
    from moum_player.library import tag_undo

    row = LibRow(path="x.wav", bpm=128.0, bpm_origin="analysis")
    e = {"path": "x.wav", "old": {"bpm": 0.0}, "new": {"bpm": 128.0}}
    p = tag_undo.plan_one(e, None, None, row)
    assert not p.changed and not p.lib_values
    row.bpm_origin = "tag"
    assert tag_undo.plan_one(e, None, None, row).lib_values["bpm"] is None


def test_replacement_cover_override_reverted(qtbot, lib, deck_db_path):
    win = build(qtbot)
    t = track(win, "Song 2")
    _synced(win, t)
    art_id = win.pdb.add_artwork(PNG, 1, 1)
    o = overrides.override_for(t, None, {})
    o.artwork_id = art_id
    win.pdb.save_overrides([o])
    win._ov[win._key(t)] = o
    win._art_files = win.pdb.artwork_files()
    win._reapply([t])
    assert track(win, "Song 2").art_file
    res = tw.write_files([(t.path, {}, PNG)], _log(win))
    assert res.written and tw.read_tags(t.path)["cover_sha"]
    _undo(win)
    assert tw.read_tags(t.path)["cover_sha"] == ""                              # no cover before
    t = _by_path(win, t.path)
    assert not t.art_file and win._key(t) not in win._ov
    assert tw.diff_for_track(t) == {}
