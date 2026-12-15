"""Review A22: one background job (ui.worker.Worker) for every worker thread - and, with it, closing the window waits
for the import / export / ffmpeg panels' jobs too (review A10)."""
import logging
import threading
import time

from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.library import importer
from moum_player.ui.worker import Worker
from test_p2_ui import lib  # noqa: F401 - the fixture


def deliver(job, timeout=5.0):
    assert job.join(timeout)
    end = time.monotonic() + timeout
    while job.running() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def test_progress_batches_and_the_result_arrive_in_order_on_the_ui_thread(qtbot):
    got, ui = [], threading.get_ident()

    def work(job):
        job.report("half")
        job.send([1, 2])
        job.report("all")
        return "ok"

    def note(kind):
        return lambda v: got.append((kind, v, threading.get_ident() == ui))

    job = Worker(work, on_progress=note("p"), on_batch=note("b"), on_done=note("d")).start()
    assert job.running()
    deliver(job)
    assert got == [("p", "half", True), ("b", [1, 2], True), ("p", "all", True), ("d", "ok", True)]
    assert not job.running() and job.result == "ok"


def test_a_failure_goes_to_on_failed_or_else_to_on_done(qtbot, caplog):
    boom = ValueError("boom")

    def work(job):
        raise boom

    failed, done = [], []
    with caplog.at_level(logging.WARNING):
        deliver(Worker(work, on_failed=failed.append, on_done=done.append).start())
    assert failed == [boom] and done == [] and "background job" in caplog.text
    deliver(Worker(work, on_done=done.append).start())
    assert done == [boom]


def test_an_expected_failure_is_not_a_warning(qtbot, caplog):
    class Stopped(Exception):
        pass

    def work(job):
        raise Stopped()

    got = []
    with caplog.at_level(logging.WARNING):
        deliver(Worker(work, expected=(Stopped,), on_failed=got.append).start())
    assert isinstance(got[0], Stopped) and "background job" not in caplog.text


def test_the_gate_stops_the_result_but_not_the_bookkeeping_or_the_batches(qtbot):
    closing, done, batches, ended = [False], [], [], []

    def work(job):
        job.send("rows")
        closing[0] = True                      # the window starts closing while the job runs
        return "result"

    job = Worker(work, on_batch=batches.append, on_done=done.append, gate=lambda: closing[0])
    job.ended.append(lambda: ended.append(True))
    deliver(job.start())
    assert batches == ["rows"] and done == [] and ended == [True]


def test_cancel_is_the_callers_event(qtbot):
    ev = threading.Event()
    seen = []

    def work(job):
        while not job.cancelled():
            time.sleep(0.01)
        seen.append(True)

    job = Worker(work, cancel=ev).start()
    ev.set()
    deliver(job)
    assert seen == [True] and job.cancel is ev


def test_a_worker_whose_panel_is_deleted_drops_what_arrives_later(qtbot):
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    panel = QWidget()
    go, got = threading.Event(), []

    def work(job):
        go.wait(5)
        job.report("late progress")
        job.send("late rows")
        return "late"

    job = Worker(work, owner=panel, on_progress=got.append, on_batch=got.append, on_done=got.append).start()
    panel.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert not shiboken6.isValid(panel) and shiboken6.isValid(job)     # the worker is not the panel's child (W1)
    go.set()
    deliver(job)
    assert got == [] and job.delivered


def test_a_panel_deleted_while_its_worker_emits_does_not_crash(qtbot):
    """Review W1: a panel closed while its job is still reporting. As a Qt child of the panel the worker could be
    destroyed in the middle of an emit (a segmentation fault, sometimes); owned by nobody it always lives on."""
    from PySide6.QtCore import QEventLoop, QObject, QTimer

    class Panel(QObject):
        def on_prog(self, _v):
            pass

    jobs, loop, state = [], QEventLoop(), {"i": 0}

    def work(job):
        for k in range(3000):
            job.report(k)
            if job.cancelled():
                break

    def step():
        if state["i"] >= 80:
            loop.quit()
            return
        p = Panel()
        jobs.append(Worker(work, owner=p, on_progress=p.on_prog).start())
        QTimer.singleShot(1, p.deleteLater)
        state["i"] += 1
        QTimer.singleShot(3, step)

    QTimer.singleShot(0, step)
    loop.exec()
    for job in jobs:
        job.cancel.set()
        assert job.join(5)
    for _ in range(20):
        QApplication.processEvents()


def test_one_worker_class_runs_every_background_thread():
    """No panel starts a bare thread with its own signal bridge any more (the synchronous waits at quit of
    deck_relink and deck_outbox aside)."""
    from pathlib import Path

    import moum_player.ui as ui
    root = Path(ui.__file__).parent
    starts = {p.relative_to(root).as_posix() for p in root.rglob("*.py") if "threading.Thread(" in p.read_text("utf-8")}
    assert starts == {"worker.py", "deck_relink_ui.py", "deck_outbox_ui.py"}
    bridges = [p.name for p in root.rglob("*.py") if "class _Bridge" in p.read_text("utf-8")]
    assert bridges == []


# ---- closing waits for the import panel's job (review A10 for the panels too) ----------------------------------

def test_closing_during_an_import_waits_and_stores_the_copied_songs(qtbot, lib, monkeypatch):
    from pathlib import Path

    from test_p2_ui import build, scanned

    real = importer.copy_file

    def slow(src, dst, cancel=None):
        time.sleep(0.25)
        return real(src, dst, cancel)

    monkeypatch.setattr(importer, "copy_file", slow)
    win = build(qtbot)
    win.SHUTDOWN_WAIT = 20.0
    stored = []
    store = win.store_import_rows

    def keep(rows, fixes):
        stored.extend(r.path for r in rows)
        return store(rows, fixes)

    monkeypatch.setattr(win, "store_import_rows", keep)
    p = scanned(qtbot, win.start_import([str(lib["inc"])]))
    p.set_option("mode", "copy")
    p.start_run()
    qtbot.wait(350)
    win._quitting = True
    win.close()
    assert not p.job.is_alive()
    copied = sorted(f.resolve() for f in paths.default_music_dir().rglob("*") if f.is_file())
    assert copied and sorted(Path(s).resolve() for s in stored) == copied


# ---- review W2, W3: closing also waits for a lookup, and stores the last batches of the jobs it stops -------------

def test_closing_waits_for_an_online_lookup_and_hands_over_its_result(qtbot):
    from moum_player.ui import online_tools
    from test_p2_ui import build
    win = build(qtbot)
    got = []

    def work(job):
        for _ in range(250):
            if job.cancelled():
                return "stopped"
            time.sleep(0.02)
        return "done"

    online_tools._start(win, work, on_fin=got.append)
    win._quitting = True
    win.close()
    assert got == ["stopped"]


def test_closing_stores_a_batch_that_arrives_while_the_jobs_stop(qtbot):
    from test_p2_ui import build
    win = build(qtbot)
    got, done = [], []

    def work(job):
        while not job.cancelled():
            time.sleep(0.01)
        time.sleep(0.2)                                  # the last values, after the cancel
        job.send({"k": {"bpm": 128.0}})
        return 1

    win.start_worker(work, done.append, batch=got.append)
    win._quitting = True
    win.close()
    assert got == [{"k": {"bpm": 128.0}}] and done == []   # the batch is stored; the result no longer used
