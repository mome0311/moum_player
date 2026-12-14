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


def test_no_progress_job_starts_while_closing(qtbot):
    from test_p2_ui import build as build_win
    win = build_win(qtbot)
    win._shutdown_done = True
    try:
        assert bg_job.run_in_overlay(win, "T", "L", lambda step, cancelled: 1, lambda r, c: None) is None
        assert win.overlay is None
    finally:
        win._shutdown_done = False
