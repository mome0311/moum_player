"""The always-on start-up timing log (startup_log.jsonl in the app data folder; tmp dirs only)."""
import json

import pytest
from PySide6.QtWidgets import QApplication

from moum_player import paths, startup_log
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui.main_window import MainWindow


@pytest.fixture(autouse=True)
def _fresh():
    startup_log.reset()
    yield
    startup_log.reset()


def _lines():
    return [json.loads(x) for x in startup_log.log_path().read_text(encoding="utf-8").splitlines() if x.strip()]


def test_log_lives_in_app_data_and_holds_marks():
    startup_log.mark("a")
    startup_log.mark("b")
    startup_log.mark("a")                                   # the first time only
    startup_log.info(tracks=5, deck_db_found=False)
    startup_log.flush()
    assert startup_log.log_path().parent == paths.app_data_dir()
    (rec,) = _lines()
    assert list(rec["marks_ms"]) == ["a", "b"]
    assert rec["info"] == {"tracks": 5, "deck_db_found": False}
    assert {"python", "pyside6", "qt"} <= set(rec["versions"])


def test_late_mark_rewrites_the_same_line():
    startup_log.mark("first_idle")
    startup_log.flush()
    startup_log.mark("bpm_analysis_started")
    (rec,) = _lines()
    assert "bpm_analysis_started" in rec["marks_ms"]


def test_keeps_only_the_last_30_launches():
    for i in range(35):
        startup_log.reset()
        startup_log._START_WALL += i                       # distinct ids even within one clock tick
        startup_log.mark("x")
        startup_log.flush()
    ids = [r["id"] for r in _lines()]
    assert len(ids) == 30 and len(set(ids)) == 30


def test_no_paths_or_names_recorded(tmp_path):
    startup_log.info(tracks=1)
    startup_log.flush()
    text = startup_log.log_path().read_text(encoding="utf-8")
    assert str(tmp_path) not in text and "Users" not in text and "\\\\" not in text


def test_never_raises(monkeypatch):
    monkeypatch.setattr(startup_log, "log_path", lambda: (_ for _ in ()).throw(OSError("no disk")))
    startup_log.mark("x")
    startup_log.info(a=1)
    startup_log.flush()
    assert startup_log.last_launch() is None
    assert "No startup" in startup_log.summary(None)


def test_damaged_file_is_survived():
    startup_log.log_path().write_text("not json\n{\n", encoding="utf-8")
    startup_log.mark("x")
    startup_log.flush()
    assert len(_lines()) == 1


def test_summary_is_readable():
    startup_log.mark("window_built")
    startup_log.info(tracks=2400)
    startup_log.flush()
    text = startup_log.summary(startup_log.last_launch())
    assert "window_built" in text and "tracks=2400" in text and "qt " in text


def _window(qtbot):
    win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    return win


def test_window_records_phases_and_help_actions(qtbot):
    win = _window(qtbot)
    for k in ("player_db_opened", "deck_db_read", "overrides_applied", "cache_built", "window_constructed"):
        assert k in startup_log._marks, k
    assert startup_log._info["deck_db_found"] is False
    win.show()
    qtbot.waitExposed(win)
    qtbot.waitUntil(lambda: "first_idle" in startup_log._marks, timeout=5000)
    assert "first_paint" in startup_log._marks
    assert startup_log.last_launch()["marks_ms"]["first_idle"] >= startup_log.last_launch()["marks_ms"]["first_paint"]
    help_items = dict(win.MENUS)["Help"]
    assert "startup_copy" in help_items and "startup_log_folder" in help_items
    win.copy_startup_timings()
    assert "first_idle" in QApplication.clipboard().text()
