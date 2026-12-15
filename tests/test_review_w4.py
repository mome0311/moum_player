"""Review W4: closing while 'Find missing covers' downloads with 'Put into the files too' ticked. Closing waits for the
download (W2) and saves the covers in player.db, but starts no file writing then - it would be stopped after a few
files, leaving only those with the new cover."""
import threading
import time

from moum_player.ui import bg_job, online_tools
from test_online_covers_tags import StoreFake, _lib_with_covered_album, build, sha


def test_closing_during_a_cover_download_saves_the_covers_but_writes_no_file(qtbot, tmp_path, deck_db_path, monkeypatch):
    _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.embed.setChecked(True)
    panel.bar.btn.click()
    online_tools.wait(win)
    picks = panel.picks()
    assert picks
    real_get, started = f.get_bytes, threading.Event()

    def slow(url):
        started.set()
        time.sleep(0.4)
        return real_get(url)

    f.get_bytes = slow
    started_jobs = []
    real_run = bg_job.run_in_overlay
    monkeypatch.setattr(bg_job, "run_in_overlay", lambda *a, **kw: started_jobs.append(a[1]) or real_run(*a, **kw))
    files = sorted((tmp_path / "m").iterdir())
    before = {p: sha(p) for p in files}
    panel.save_btn.click()
    assert started.wait(5)
    win._quitting = True
    win.close()
    time.sleep(0.5)
    assert {p: sha(p) for p in files} == before                       # no file was half done
    assert started_jobs == []                                         # no new job while closing
    covered = [t for t in win.cache.tracks if win._key(t) in win._ov and win._ov[win._key(t)].artwork_id]
    assert covered                                                    # the downloaded covers are in player.db
    # review W5: the files that did not get their cover are kept for Edit > Write tags to files..., listed first
    from moum_player.library.player_db import path_key
    keys = {path_key(t.path) for t in covered}
    assert win.tags_pending and win.tags_pending <= keys
    again = build(qtbot)                                              # the next start
    assert again.tags_pending == win.tags_pending
    again.close()


def test_covers_put_into_the_files_are_not_left_listed(qtbot, tmp_path, deck_db_path, monkeypatch):
    """Review W5: a cover download that puts the covers into the files leaves nothing in the list."""
    _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.embed.setChecked(True)
    panel.bar.btn.click()
    online_tools.wait(win)
    assert panel.picks()
    files = sorted((tmp_path / "m").iterdir())
    before = {p: sha(p) for p in files}
    panel.save_btn.click()
    online_tools.wait(win)
    win.wait_jobs()
    qtbot.waitUntil(lambda: win.overlay is None, timeout=5000)
    assert {p: sha(p) for p in files} != before                       # the covers are in the files
    assert win.tags_pending == set()
    win.close()


def test_no_progress_job_starts_while_closing(qtbot):
    from test_p2_ui import build as build_win
    win = build_win(qtbot)
    win._shutdown_done = True
    try:
        assert bg_job.run_in_overlay(win, "T", "L", lambda step, cancelled: 1, lambda r, c: None) is None
        assert win.overlay is None
    finally:
        win._shutdown_done = False


def test_files_write_tags_cannot_write_are_not_listed(qtbot, tmp_path, deck_db_path, monkeypatch):
    """Review W5-a: a song in a format Edit > Write tags to files... cannot write (.aac, .wma) is not kept in the
    list: it would never leave it."""
    from moum_player.library import tag_writer
    from moum_player.library.player_db import path_key

    _lib_with_covered_album(tmp_path, deck_db_path)
    f = StoreFake()
    monkeypatch.setattr(online_tools, "FETCHER", lambda: f)
    files = sorted((tmp_path / "m").iterdir())
    no = str(files[0])
    real_can = tag_writer.can_write
    monkeypatch.setattr(tag_writer, "can_write", lambda p: str(p) != no and real_can(p))
    win = build(qtbot)
    win.open_find_covers()
    online_tools.wait(win)
    panel = win.overlay.panel
    panel.embed.setChecked(True)
    panel.bar.btn.click()
    online_tools.wait(win)
    assert panel.picks()
    monkeypatch.setattr(bg_job, "run_in_overlay", lambda *a, **kw: None)   # another task in the way: all stay listed
    panel.save_btn.click()
    online_tools.wait(win)
    assert win.tags_pending
    assert path_key(no) not in win.tags_pending
    win.close()
