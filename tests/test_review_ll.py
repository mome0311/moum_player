"""Review LL1 / LL2 (fix/leftovers): the list of songs whose edits are not in their files yet (E4) does not keep
marks for ever, and a failed save of it is tried again."""
import os

from moum_player.library import tag_writer as tw
from moum_player.library.player_db import path_key
from test_ui_u2 import build, lib, track  # noqa: F401 - the fixture


def test_ll1_a_full_check_drops_marks_that_need_nothing(qtbot, lib, monkeypatch):
    win = build(qtbot)
    differs, matches, unreadable = track(win, "Song 6"), track(win, "Song 1"), track(win, "Song 7")
    away = track(win, "Song 5")
    away.missing = True                                                   # a file not there now (a drive unplugged)
    gone = path_key(os.path.join(str(lib), "moved-or-deleted.wav"))      # no longer in the library

    def diff(t):
        if t.path == unreadable.path:
            raise tw.TagWriteError("locked")
        return {"title": ("x", "y")} if t.path == differs.path else {}

    monkeypatch.setattr(tw, "diff_for_track", diff)
    marks = {path_key(t.path) for t in (differs, matches, unreadable, away)} | {gone}
    win.tags_pending = marks
    panel = win.open_write_tags()
    win.wait_jobs()
    qtbot.waitUntil(lambda: panel.state == "preview", timeout=5000)
    assert win.tags_pending == {path_key(t.path) for t in (differs, unreadable, away)}
    assert panel.items[0][0] is differs                                   # still listed first
    win.close()
    assert build(qtbot).tags_pending == {path_key(t.path) for t in (differs, unreadable, away)}   # saved


def test_ll1_a_stopped_check_and_marks_added_meanwhile_are_left_alone(qtbot, lib, monkeypatch):
    win = build(qtbot)
    a, b = track(win, "Song 2"), track(win, "Song 3")
    win.tags_pending = {path_key(a.path), "gone-key"}
    real = tw.diff_for_track

    def diff(t):                                                          # an edit is saved while the check runs
        if t.path == a.path:
            win.tags_pending = win.tags_pending | {path_key(b.path)}
        return {} if t.path == b.path else real(t)

    monkeypatch.setattr(tw, "diff_for_track", diff)
    panel = win.open_write_tags()
    win.wait_jobs()
    qtbot.waitUntil(lambda: panel.state == "preview", timeout=5000)
    assert path_key(b.path) in win.tags_pending                           # added after the check started
    assert "gone-key" not in win.tags_pending
    win.close()

    win = build(qtbot)
    win.tags_pending = {"gone-key"}

    def stop(t):
        win._jobs[-1].cancel.set()                                        # Cancel while checking
        return {}

    monkeypatch.setattr(tw, "diff_for_track", stop)
    win.open_write_tags()
    win.wait_jobs()
    qtbot.waitUntil(lambda: win.overlay is None, timeout=5000)
    assert win.tags_pending == {"gone-key"}                               # not the whole library: nothing dropped
    win.close()


def test_ll2_a_failed_save_is_tried_again(qtbot, lib, monkeypatch):
    win = build(qtbot)
    real = win.pdb.set_session
    monkeypatch.setattr(win.pdb, "set_session", lambda values: False)    # player.db could not be written
    win.tags_pending = {"k1"}
    assert win.pdb.session(win.TAGS_PENDING_KEY) in (None, "[]")
    monkeypatch.setattr(win.pdb, "set_session", real)
    win.tags_pending = {"k1"}                                             # the same list again: written now
    assert win.pdb.session(win.TAGS_PENDING_KEY) == '["k1"]'
    win.close()


def test_ll_a_a_song_marked_again_during_the_check_keeps_its_mark(qtbot, lib, monkeypatch):
    """Review LL-a: an old mark (the file already matches) that is made again after the check looked at the song -
    an edit while another task runs - stays."""
    win = build(qtbot)
    a, b = track(win, "Song 2"), track(win, "Song 4")
    key = path_key(a.path)
    win.tags_pending = {key}

    def diff(t):
        if t.path == b.path:                                              # after Song 2 was looked at
            win.mark_tags_pending({key})
        return {}

    monkeypatch.setattr(tw, "diff_for_track", diff)
    order = [t for t in win.cache.tracks]
    assert order.index(a) < order.index(b)
    panel = win.open_write_tags()
    win.wait_jobs()
    qtbot.waitUntil(lambda: panel.state == "preview", timeout=5000)
    assert win.tags_pending == {key}
    assert win._tags_marked_since is None                                 # the check is over
    win.close()


def test_ll_b_closing_saves_a_list_whose_save_failed(qtbot, lib, monkeypatch):
    """Review LL-b: the list is saved again when moum player saves where playback was (closing)."""
    win = build(qtbot)
    real = win.pdb.set_session
    monkeypatch.setattr(win.pdb, "set_session", lambda values: False)
    win.tags_pending = {"k1"}
    monkeypatch.setattr(win.pdb, "set_session", real)
    win._save_session()
    assert win.pdb.session(win.TAGS_PENDING_KEY) == '["k1"]'
    win.close()
    assert build(qtbot).tags_pending == {"k1"}
