"""Fixes from the review's P3 list and the notes (N1-N5) of the fix/review-p2 re-review."""
from __future__ import annotations

import threading
import time

from PySide6.QtWidgets import QApplication

from synth import make_deck_db


def _slow_overlay_job(win, seconds, stored):
    from moum_player.ui.bg_job import run_in_overlay
    started = threading.Event()

    def work(step, cancelled):
        started.set()
        time.sleep(seconds)
        return "moved one file"

    run_in_overlay(win, "Move", "Moving…", work, lambda r, c: stored.append(r))
    assert started.wait(5)


# ---- N1 / N5: closing waits for a task, but not forever and not while Windows logs off -----------------------

def test_closing_past_the_limit_closes_without_the_result(qtbot, deck_db_path):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.SHUTDOWN_WAIT = 0.5
    stored = []
    _slow_overlay_job(win, 3, stored)
    t0 = time.monotonic()
    win._quitting = True
    win.close()
    assert time.monotonic() - t0 < 4.5 and stored == []      # (the jobs get a last 2 s join)


def test_closing_waits_only_seconds_while_windows_logs_off(qtbot, deck_db_path, monkeypatch):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    win.SESSION_END_WAIT = 0.5
    monkeypatch.setattr(type(win), "_saving_session", staticmethod(lambda: True))
    stored = []
    _slow_overlay_job(win, 3, stored)
    t0 = time.monotonic()
    win.close()
    assert time.monotonic() - t0 < 4.5 and stored == []      # (the jobs get a last 2 s join)


def test_close_now_on_the_note_ends_the_wait_and_the_window_is_locked_meanwhile(qtbot, deck_db_path):
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    seen = {}

    def press_close_now():
        seen["locked"] = not win.transport.isEnabled() or not win.transport.parentWidget().isEnabled()
        acts = win._toast_args[1]
        seen["buttons"] = [a for a, _cb, _p in acts]
        acts[0][1]()

    t = threading.Thread(target=time.sleep, args=(5,), daemon=True)
    t.start()
    from PySide6.QtCore import QTimer
    QTimer.singleShot(600, press_close_now)
    t0 = time.monotonic()
    assert win.wait_threads([t], limit=30) is False
    assert time.monotonic() - t0 < 3
    assert seen["locked"] and seen["buttons"] == ["Close now"]
    assert win.transport.isEnabled() and win.transport.parentWidget().isEnabled()   # put back for a non-closing caller
    QApplication.processEvents()


# ---- N2: "copied" and "added" are told apart when copies could not be saved ---------------------------------

def test_import_done_says_added_and_copied_apart(qtbot, deck_db_path):
    from PySide6.QtWidgets import QLabel

    from moum_player.library import importer
    from moum_player.library.player_db import LibRow
    from moum_player.ui.import_panel import ImportPanel
    from test_p2_ui import build
    make_deck_db(deck_db_path, [])
    win = build(qtbot)
    p = ImportPanel(win, [], start=False)
    qtbot.addWidget(p)
    rows = [LibRow(path=f"/m/A/{i}.flac", mode="copy") for i in range(4)]
    p.run_res = importer.RunResult(added=rows)
    p.unsaved = [r.path for r in rows]
    p.store_error = "disk full"
    p.step = "done"
    p.rebuild()
    text = " ".join(lb.text() for lb in p.findChildren(QLabel))
    assert "0 songs added to the library (4 copied to" in text
    assert "0 songs copied to" not in text
