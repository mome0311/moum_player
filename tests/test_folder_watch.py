"""Watch folders: the debounce (a fake clock), what is added / flagged, the window glue. Synthetic files in tmp;
moum deck's registration is faked; nothing sleeps."""
import os
from pathlib import Path

import pytest

from moum_player.library import folder_watch as fw
from moum_player.library import importer
from moum_player.library.player_db import LibRow, path_key
from synth import write_audio
from test_ui_u3 import build, lib  # noqa: F401


def wav(path, value=0.05):
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(write_audio(path, 8000, 8000, value=value, subtype="PCM_16"))


def snap_of(*paths):
    return {path_key(p): (p, os.path.getsize(p), os.path.getmtime(p)) for p in paths}


# ---- the pure part --------------------------------------------------------------------------------------------------
def test_snapshot_lists_only_enabled_music_types(tmp_path):
    a = wav(tmp_path / "a" / "one.wav")
    (tmp_path / "a" / "note.txt").write_text("x")
    (tmp_path / "a" / "._junk.wav").write_bytes(b"x")
    (tmp_path / "$RECYCLE.BIN").mkdir()
    wav(tmp_path / "$RECYCLE.BIN" / "bin.wav")
    (tmp_path / "a" / "two.m4a").write_bytes(b"x")
    s = fw.snapshot([str(tmp_path)], ["wav", "flac", "m4a"], ffmpeg=False)
    assert [v[0] for v in s.values()] == [a]
    assert len(fw.snapshot([str(tmp_path)], ["wav", "m4a"], ffmpeg=True)) == 2
    assert fw.snapshot([str(tmp_path)], ["flac"]) == {}


def test_debounce_waits_until_the_file_stops_changing(tmp_path):
    f = wav(tmp_path / "new.wav")
    st = fw.WatchState(debounce=5.0)
    p = st.poll(snap_of(f), set(), [], [str(tmp_path)], now=100.0)
    assert p.ready == [] and p.waiting == 1                   # just seen
    p = st.poll(snap_of(f), set(), [], [str(tmp_path)], now=103.0)
    assert p.ready == [] and p.waiting == 1                   # unchanged, but only 3 s
    with open(f, "ab") as fh:                                 # still being copied: it grew
        fh.write(b"\0" * 100)
    p = st.poll(snap_of(f), set(), [], [str(tmp_path)], now=106.0)
    assert p.ready == [] and p.waiting == 1                   # the clock starts again
    p = st.poll(snap_of(f), set(), [], [str(tmp_path)], now=112.0)
    assert p.ready == [f] and p.waiting == 0


def test_known_and_handled_files_are_left_alone(tmp_path):
    f = wav(tmp_path / "x.wav")
    g = wav(tmp_path / "y.wav", 0.1)
    st = fw.WatchState(debounce=0)
    snap = snap_of(f, g)
    st.poll(snap, {path_key(f)}, [], [str(tmp_path)], now=1)
    p = st.poll(snap, {path_key(f)}, [], [str(tmp_path)], now=2)
    assert p.ready == [g]                                       # f is in the library (maybe removed by the user): never again
    st.mark_done(snap, [g])
    p = st.poll(snap, {path_key(f)}, [], [str(tmp_path)], now=3)
    assert p.ready == [] and p.waiting == 0
    with open(g, "ab") as fh:
        fh.write(b"\0")
    snap = snap_of(f, g)
    assert st.poll(snap, {path_key(f)}, [], [str(tmp_path)], now=4).waiting == 1      # changed: looked at again


def row(path, missing=False):
    return LibRow(path=path, title="t", artist="a", album="b", size=1, mtime=1.0, missing=missing)


def test_gone_and_back_rows_are_picked_for_the_rescan(tmp_path):
    here, gone, back = wav(tmp_path / "here.wav"), str(tmp_path / "gone.wav"), wav(tmp_path / "back.wav")
    elsewhere = str(tmp_path.parent / "elsewhere" / "z.wav")
    rows = [row(here), row(gone), row(back, missing=True), row(elsewhere), row(str(tmp_path / "old.wav"), missing=True)]
    p = fw.WatchState().poll(snap_of(here, back), {path_key(r.path) for r in rows}, rows, [str(tmp_path)], now=1)
    assert [r.path for r in p.gone] == [gone, back]            # not the one outside the folders, not the already-missing one


def test_watch_roots_skip_missing_and_nested_folders(tmp_path):
    (tmp_path / "lib" / "sub").mkdir(parents=True)
    (tmp_path / "other").mkdir()
    roots = fw.watch_roots(str(tmp_path / "lib"), [(str(tmp_path / "lib" / "sub"), "copy"),
                                                   (str(tmp_path / "other"), "link"), (str(tmp_path / "nope"), "link")])
    assert sorted(os.path.basename(r) for r in roots) == ["lib", "other"]


# ---- in the window --------------------------------------------------------------------------------------------------
@pytest.fixture
def watching(qtbot, lib):
    win = build(qtbot)
    win.settings.set("deck_register", False)
    win.watch.state = fw.WatchState(debounce=0)
    win.set_setting("watch_folders", True)
    win.watch._timer.stop()                                    # the test polls by hand
    dest = win.import_dest()
    os.makedirs(dest, exist_ok=True)
    win.pdb.add_folders([(dest, "copy")])
    return win, dest


def poll(win):
    job = win.watch.poll()
    win.wait_jobs()
    return job


def test_off_by_default_and_nothing_runs():
    from moum_player.settings import DEFAULTS

    assert DEFAULTS["watch_folders"] is False


def test_new_files_are_added_after_the_debounce_with_a_toast(watching):
    win, dest = watching
    n0 = len(win._own_rows)
    a, b = wav(Path(dest) / "Alpha" / "A.wav", 0.01), wav(Path(dest) / "Alpha" / "B.wav", 0.2)
    assert poll(win) is not None
    assert len(win._own_rows) == n0                            # seen once: waiting
    assert win.watch._timer.interval() == int(fw.BUSY_SEC * 1000)      # a quick second look
    poll(win)
    assert len(win._own_rows) == n0 + 2
    assert {path_key(r.path) for r in win._own_rows} >= {path_key(a), path_key(b)}
    assert os.path.exists(a) and os.path.exists(b)             # in place: nothing copied or moved
    assert win.toast_text() == "Added 2 songs"
    assert win.watch._timer.interval() == int(fw.IDLE_SEC * 1000)
    poll(win)
    assert len(win._own_rows) == n0 + 2                        # not added twice


def test_a_removed_song_is_not_brought_back(watching):
    win, dest = watching
    f = wav(Path(dest) / "R.wav")
    poll(win)
    poll(win)
    n = len(win._own_rows)
    tr_ = next(t for t in win._deck_tracks if path_key(t.path) == path_key(f))
    win.remove_from_library([tr_])                             # "Remove from library": the file stays on disk
    assert os.path.exists(f)
    poll(win)
    poll(win)
    assert len(win._own_rows) == n and win.toast_text() != "Added 1 song"


def test_file_types_setting_is_respected(watching):
    win, dest = watching
    win.settings.set("import_types", ["flac"])
    n0 = len(win._own_rows)
    wav(Path(dest) / "W.wav")
    poll(win)
    poll(win)
    assert len(win._own_rows) == n0


def test_missing_files_are_flagged_never_deleted(watching):
    win, dest = watching
    f = wav(Path(dest) / "M.wav")
    poll(win)
    poll(win)
    row_ = next(r for r in win._own_rows if path_key(r.path) == path_key(f))
    assert not row_.missing
    os.remove(f)
    poll(win)
    row_ = next(r for r in win._own_rows if path_key(r.path) == path_key(f))
    assert row_.missing                                       # still in the library, flagged
    wav(Path(f))
    poll(win)
    row_ = next(r for r in win._own_rows if path_key(r.path) == path_key(f))
    assert not row_.missing                                   # came back: the flag is gone


def test_deck_registration_follows_the_setting(watching, monkeypatch):
    win, dest = watching
    calls = []
    from moum_player.library import deck_link

    monkeypatch.setattr(deck_link, "register_folders",
                        lambda db, folders, **kw: calls.append(list(folders)) or deck_link.LinkResult(deck_link.ADDED))
    wav(Path(dest) / "D1.wav")
    poll(win)
    poll(win)
    assert calls == []                                          # deck_register is off
    win.settings.set("deck_register", True)
    wav(Path(dest) / "D2.wav", 0.3)
    poll(win)
    poll(win)
    assert len(calls) == 1 and os.path.normcase(calls[0][0]) == os.path.normcase(os.path.abspath(dest))


def test_skipped_while_busy_or_off(watching):
    win, dest = watching
    win.settings.set("watch_folders", False)
    assert win.watch.poll() is None and not win.watch._timer.isActive()
    win.set_setting("watch_folders", True)
    assert win.watch._timer.isActive()                          # turned on: the first walk is scheduled
    win.watch._timer.stop()
    win._rescan_job = object()
    assert win.watch.poll() is None
    win._rescan_job = None
    win.set_setting("watch_folders", False)
    assert not win.watch._timer.isActive()


def test_settings_row_toggles_the_watch(qtbot, lib):
    win = build(qtbot)
    win.open_settings("library")
    t = win.settings_panel().controls["Watch folders"]
    assert t.isEnabled() and not t.isChecked()
    t.setChecked(True)
    assert win.settings.get("watch_folders") is True and win.watch._timer.isActive()
    win.settings_panel().controls["Watch folders"].setChecked(False)
    assert win.settings.get("watch_folders") is False and not win.watch._timer.isActive()
    win.close_settings_window()


def test_importer_split_uses_library_and_link_modes(tmp_path):
    inside, outside = tmp_path / "lib", tmp_path / "out"
    a, b = wav(inside / "a.wav"), wav(outside / "b.wav", 0.2)
    res = importer.scan([a, b], ["wav"], False, importer.LibraryIndex())
    assert len(res.items) == 2


def test_no_walk_while_a_convert_or_cd_window_is_open(watching):
    win, dest = watching

    class Open:
        def isVisible(self):
            return True

    win._convert_win = Open()
    assert win.watch.poll() is None
    win._convert_win = None
    win._cd_win = Open()
    assert win.watch.poll() is None
    win._cd_win = None
