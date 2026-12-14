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


def test_a_worker_belonging_to_a_deleted_panel_drops_its_result(qtbot):
    import shiboken6
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    panel = QWidget()
    go, got = threading.Event(), []

    def work(job):
        go.wait(5)
        return "late"

    job = Worker(work, parent=panel, on_done=got.append).start()
    panel.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    assert not shiboken6.isValid(job)           # the panel and its worker are gone
    go.set()
    assert job.join(5)
    for _ in range(5):
        QApplication.processEvents()
    assert got == []


def test_one_worker_class_runs_every_background_thread():
    """No panel starts a bare thread with its own signal bridge any more (deck_relink's synchronous wait at quit
    aside)."""
    from pathlib import Path

    import moum_player.ui as ui
    root = Path(ui.__file__).parent
    starts = {p.relative_to(root).as_posix() for p in root.rglob("*.py") if "threading.Thread(" in p.read_text("utf-8")}
    assert starts == {"worker.py", "deck_relink_ui.py"}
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
