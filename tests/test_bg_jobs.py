"""Bulk operations run on a worker thread behind a progress panel with Cancel (ui/bg_job.py): duplicate
search, artist-name merge (file writing), tag completion (file writing), cover embedding. Proves: the
work is off the UI thread, progress arrives, Cancel stops early and keeps what was done, and the
results equal the synchronous path. Offscreen Qt, tmp data only, no network."""
import shutil
import threading

from PySide6.QtWidgets import QApplication

from moum_player.library import artwork, duplicates as dup, tag_suggest, tag_writer
from moum_player.library.models import Track
from moum_player.library.player_db import LibRow
from moum_player.ui import online_tools, tidy
from moum_player.ui.bg_job import ProgressPanel
from p2_helpers import make_song
from synth import make_deck_db
from test_artist_variants import _setup
from test_online_covers_tags import png
from test_p2_ui import build


def _pump_until(pred, timeout=10.0):
    import time

    end = time.monotonic() + timeout
    while not pred() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    return pred()


def _dupe_tracks(tmp_path, n=6):
    out = []
    for i in range(n):
        a = make_song(tmp_path / f"a{i}.flac", f"S{i}", "Artist", value=0.1 + i / 40)
        b = tmp_path / f"b{i}.flac"
        shutil.copy2(a, b)
        out += [Track(id=2 * i, path=str(a), title=f"S{i}", artist="Artist", duration=1.0, file_format="flac"),
                Track(id=2 * i + 1, path=str(b), title=f"S{i}", artist="Artist", duration=1.0, file_format="flac")]
    return out


# ---- library level ------------------------------------------------------------------------------------------
def test_duplicates_find_reports_progress_and_same_result(tmp_path):
    ts = _dupe_tracks(tmp_path)
    seen = []
    plain = dup.find(ts)
    with_cb = dup.find(ts, lambda i, n: seen.append((i, n)), cancelled=lambda: False)
    key = lambda gs: sorted((g.kind, sorted(t.id for t in g.tracks)) for g in gs)       # noqa: E731
    assert key(plain) == key(with_cb) and len(plain) == 6
    assert seen and seen[-1] == (12, 12)


def test_duplicates_find_cancel_stops_between_files(tmp_path):
    ts = _dupe_tracks(tmp_path)
    hashed = []

    def hash_fn(p):
        hashed.append(p)
        return dup.file_hash(p)

    groups = dup.find(ts, hash_fn=hash_fn, cancelled=lambda: len(hashed) >= 4)
    assert len(hashed) == 4 and len(groups) < 6
    assert dup.find(ts, cancelled=lambda: True) == []


# ---- duplicates through the window ----------------------------------------------------------------------------
def test_duplicate_search_is_off_the_ui_thread_with_progress_and_cancel(qtbot, tmp_path, deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, [{"rel_path": str(make_song(tmp_path / "x.flac", "X", "Y")), "title": "X",
                                 "artist": "Y", "duration_sec": 1.0}])
    win = build(qtbot)
    main = threading.current_thread()
    ran = {}
    started = threading.Event()

    def fake_find(tracks, progress=None, hash_fn=None, cancelled=None):
        ran["thread"] = threading.current_thread()
        progress(3, 10)
        started.set()
        for _ in range(2000):                       # waits for Cancel (at most ~10 s)
            if cancelled():
                ran["cancelled"] = True
                break
            threading.Event().wait(0.005)
        return []

    monkeypatch.setattr(dup, "find", fake_find)
    win.open_duplicates()
    assert isinstance(win.overlay.panel, ProgressPanel) and win.overlay.panel.busy()
    assert started.wait(5)
    assert _pump_until(lambda: "3 of 10" in win.overlay.panel.status.text())      # progress reached the panel
    assert 0.29 < win.overlay.panel.bar.frac < 0.31
    win.overlay.panel.cancel_btn.click()                                           # Cancel
    win.wait_jobs()
    assert ran["thread"] is not main and ran.get("cancelled")
    assert win.overlay is None and win.toast.isVisible()


# ---- merge artist names: file writing -------------------------------------------------------------------------
def _merge_win(qtbot, tmp_path, deck_db_path):
    _setup(tmp_path, deck_db_path)
    win = build(qtbot)
    own = make_song(tmp_path / "own" / "o.flac", "Own", "neon coast", "Night", track=5)
    win.pdb.add_library([LibRow(path=str(own), title="Own", artist="neon coast", album="Night", track_number=5)])
    win._own_changed()
    return win, own


RENAMES = {"neon coast": "Neon Coast", "ＮＥＯＮ ＣＯＡＳＴ": "Neon Coast"}


def test_merge_writes_files_off_thread_with_same_result_as_sync(qtbot, tmp_path, deck_db_path, monkeypatch):
    win, own = _merge_win(qtbot, tmp_path, deck_db_path)
    main = threading.current_thread()
    threads, steps = [], []
    real = tag_writer.write_files

    def spy(items, log=None, cancel=None, progress=None):
        threads.append(threading.current_thread())
        return real(items, log, cancel, lambda i, n: (steps.append((i, n)), progress and progress(i, n)))

    monkeypatch.setattr(tag_writer, "write_files", spy)
    assert tidy.merge_artists(win, RENAMES, write_tags=True, background=True) == 3
    assert isinstance(win.overlay.panel, ProgressPanel) or win.overlay is None   # progress panel while it runs
    win.wait_jobs()
    assert threads and all(t is not main for t in threads)
    assert steps and steps[-1] == (3, 3)
    assert tag_writer.read_tags(own)["artist"] == "Neon Coast"                  # same as the synchronous test
    assert {t.artist for t in win.cache.tracks} == {"Neon Coast"} and win.overlay is None
    win.toast.button("Undo").click()
    win.wait_jobs()
    assert tag_writer.read_tags(own)["artist"] == "neon coast"


def test_merge_cancel_keeps_overrides_and_files_done(qtbot, tmp_path, deck_db_path, monkeypatch):
    win, own = _merge_win(qtbot, tmp_path, deck_db_path)
    real = tag_writer.write_files
    done = []

    def spy(items, log=None, cancel=None, progress=None):
        # the user presses Cancel after the first file
        return real(items, log, lambda: len(done) >= 1,
                    lambda i, n: (done.append(i), progress and progress(i, n)))

    monkeypatch.setattr(tag_writer, "write_files", spy)
    tidy.merge_artists(win, RENAMES, write_tags=True, background=True)
    win.wait_jobs()
    assert done == [1]                                                           # stopped after one file
    assert {t.artist for t in win.cache.tracks} == {"Neon Coast"}                # library changes are kept
    deck = tmp_path / "deck_music"
    changed = [own, deck / "d2.flac", deck / "d3.flac"]                          # the files the merge rewrites
    assert sum(tag_writer.read_tags(p).get("artist") == "Neon Coast" for p in changed) == 1   # one done, rest kept


# ---- complete tags: file writing ----------------------------------------------------------------------------
def test_apply_tags_background_matches_sync(qtbot, tmp_path, deck_db_path, monkeypatch):
    _setup(tmp_path, deck_db_path)
    win = build(qtbot)
    monkeypatch.setattr(win, "_reapply", lambda tracks: None)
    srcs = [make_song(tmp_path / "t" / f"0{i} S.flac") for i in (1, 2, 3)]
    tracks = [Track(id=900 + i, path=str(p), title=f"0{i} S", own=True) for i, p in enumerate(srcs, 1)]
    main = threading.current_thread()
    threads = []
    real = tag_writer.write_files

    def spy(items, log=None, cancel=None, progress=None):
        threads.append(threading.current_thread())
        return real(items, log, cancel, progress)

    monkeypatch.setattr(tag_writer, "write_files", spy)
    picks = [(t, {"title": f"Song {i}", "track_no": i}) for i, t in enumerate(tracks, 1)]
    assert online_tools.apply_tags(win, picks, write_tags=True, background=True) == 3
    win.wait_jobs()
    assert threads and threads[0] is not main
    assert [tag_writer.read_tags(p)["title"] for p in srcs] == ["Song 1", "Song 2", "Song 3"]


# ---- covers: embedding ----------------------------------------------------------------------------------------
def test_apply_covers_embeds_off_thread_and_cancel_keeps_done(qtbot, tmp_path, deck_db_path, monkeypatch):
    from moum_player.library import cover_fetch
    from moum_player.library.cache import album_key
    from test_ui_sources import _lib

    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    a = next(a for a in win.cache.albums() if a.name == "Alb X")
    need = online_tools._needs_for_keys(win, [album_key(a.tracks[0])])[0]
    need.own_paths = [t.path for t in a.tracks]
    n_files = len(need.own_paths)
    main = threading.current_thread()
    threads = []
    real = tag_writer.write_tags

    def spy(p, values, cover=None, **kw):
        threads.append(threading.current_thread())
        return real(p, values, cover, **kw)

    monkeypatch.setattr(tag_writer, "write_tags", spy)       # embedding goes through write_files (review A7)
    assert online_tools.apply_covers(win, [(need, png())], embed=True, background=True) >= 1
    win.wait_jobs()
    assert len(threads) == n_files and all(t is not main for t in threads)
    assert all(artwork.embedded_artwork(p) == png() for p in need.own_paths)

    # cancel: only the first file gets the cover
    for p in need.own_paths:
        cover_fetch.remove_cover(p)
    got = []
    emb, stopped = online_tools._embed_all([(p, png()) for p in need.own_paths], lambda: len(got) >= 1,
                                           lambda i, n: got.append(i))
    assert stopped is (n_files > 1) and len(emb) == min(1, n_files)
    sync, _s = online_tools._embed_all([(p, png()) for p in need.own_paths])
    assert len(sync) == n_files


def test_starting_another_job_does_not_cancel_a_running_one(qtbot, tmp_path, deck_db_path, monkeypatch):
    make_deck_db(deck_db_path, [{"rel_path": str(make_song(tmp_path / "x.flac", "X", "Y")), "title": "X",
                                 "artist": "Y", "duration_sec": 1.0}])
    win = build(qtbot)
    release = threading.Event()
    state = {}

    def slow_find(tracks, progress=None, hash_fn=None, cancelled=None):
        release.wait(5)
        state["cancelled"] = cancelled()
        return []

    monkeypatch.setattr(dup, "find", slow_find)
    win.open_duplicates()
    panel = win.overlay.panel
    from moum_player.ui.bg_job import run_in_overlay

    assert run_in_overlay(win, "x", "y", lambda s, c: None, lambda r, c: None) is None     # refused
    assert win.overlay.panel is panel and not panel.cancelled
    release.set()
    win.wait_jobs()
    assert state["cancelled"] is False


def test_every_panel_entry_point_refuses_while_a_job_runs(qtbot, tmp_path, deck_db_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    from moum_player.ui import dupes_relink, health_check_ui

    def _no_dialog(*a, **k):
        raise AssertionError("a file dialog opened: the busy check is missing")

    for name in ("getExistingDirectory", "getOpenFileNames", "getOpenFileName"):
        monkeypatch.setattr(QFileDialog, name, staticmethod(_no_dialog))

    make_deck_db(deck_db_path, [{"rel_path": str(make_song(tmp_path / "x.flac", "X", "Y")), "title": "X",
                                 "artist": "Y", "duration_sec": 1.0}])
    win = build(qtbot)
    panel = ProgressPanel("Running", "x")
    win._open_overlay(panel, "Running")
    cancelled = []
    panel.cancel_requested.connect(lambda: cancelled.append(1))
    toasts = []
    win.show_toast = lambda text, *a, **k: toasts.append(text)
    t = win.cache.tracks[:1]
    entries = [win.open_relink, win.open_fix_garbled, win.open_organise, win.open_tidy_remixes, win.open_merge_artists,
               win.open_duplicates, win.open_find_covers, win.open_complete_tags, win.open_write_tags,
               win.open_undo_tags, win.open_export, win.open_notices, win.open_ffmpeg_install, win.show_mini,
               lambda: win.start_import([]), lambda: win.open_find_covers(["k"]),
               lambda: win.add_folder(), lambda: win.add_files(), lambda: win.import_itunes(),
               lambda: health_check_ui.open_panel(win),
               lambda: win._show_edit("song", t, None),
               lambda: dupes_relink.apply_duplicates(win, t, False)]
    for fn in entries:
        n = len(toasts)
        fn()
        assert len(toasts) == n + 1, fn
        assert win.overlay is not None and win.overlay.panel is panel
        assert not panel.cancelled and not cancelled
