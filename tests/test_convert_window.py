"""The Convert window (Edit > Convert...): a separate top-level window, reused; preview with skip reasons; a run
with a backup folder; deck songs are recorded as moves; the settings rows. Offscreen Qt, synthetic data in tmp."""
import dataclasses
import os
import sqlite3
from pathlib import Path

from PySide6.QtWidgets import QApplication

from moum_player.library import deck_sync
from moum_player.library.player_db import path_key
from moum_player.ui.convert_window import ConvertWindow
from test_ui_u3 import build, lib  # noqa: F401  (lib is a fixture)


def _songs(win, n):
    return [t for t in win.cache.tracks if str(t.path).endswith(".wav") and os.path.exists(t.path)][:n]


def _result_lines(w):
    return [w.list.item(i).text() for i in range(w.list.count())]


def test_opens_as_one_separate_window_and_previews_skips(qtbot, lib):
    win = build(qtbot)
    ts = _songs(win, 3)
    ghost = [dataclasses.replace(ts[0], path=str(Path(ts[0].path).with_name("gone.wav")))]
    w = win.open_convert(ts + ghost)
    assert isinstance(w, ConvertWindow) and w.isWindow() and w.isVisible() and w.parent() is None
    assert win.open_convert(ts) is w and len(w.tracks) == 3
    w.set_tracks(ts + ghost)
    lines = _result_lines(w)
    assert len(lines) == 4 and all("→" in x for x in lines[:3]) and "missing" in lines[3]
    assert w.start_btn.isEnabled() and "3 will be converted" in w.summary.text()
    win.close_convert_window()
    assert win._convert_win is None


def test_menu_and_context_entries(qtbot, lib):
    win = build(qtbot)
    assert "convert" in win.actions_by_name and "convert" in dict(win.MENUS)["Library"]
    assert win.open_convert([]) is None                      # nothing selected: a toast, no window
    assert win._convert_win is None


def test_run_with_backup_converts_records_deck_moves_and_keeps_deck_db(qtbot, lib, tmp_path):
    win = build(qtbot)
    # Convert itself leaves moum deck's database alone; the automatic re-pointing that follows it (tested below,
    # in test_convert_then_moum_deck_points_to_the_new_files) would race the byte comparison, so it is off here.
    win.settings.set("deck_auto_relink", False)
    ts = _songs(win, 3)
    olds = [t.path for t in ts]
    w = win.open_convert(ts)
    backup = tmp_path / "bk"
    w.backup_dir = str(backup)
    w._set_backup(True)
    deck_before = Path(win.deck_db_path()).read_bytes()
    assert w.start_btn.isEnabled()
    w.start()
    win.wait_jobs()
    QApplication.processEvents()
    assert w.state == "done" and len(w.outcome.done) == 3
    news = [str(Path(p).with_suffix(".aiff")) for p in olds]
    assert all(os.path.exists(p) for p in news) and not any(os.path.exists(p) for p in olds)
    assert sorted(len(list(backup.rglob("*.wav"))) for _ in [0]) == [3]
    assert sorted(win.pdb.pending_moves()) == sorted(zip(olds, news))
    assert Path(win.deck_db_path()).read_bytes() == deck_before
    shown = {path_key(t.path) for t in win.cache.tracks}
    assert all(path_key(p) in shown for p in news) and not any(path_key(p) in shown for p in olds)
    assert "moum deck" in w.note.text() and w.open_btn.isVisibleTo(w)
    assert any(x.startswith("✓") for x in _result_lines(w))
    win.close_convert_window()


def test_backup_folder_inside_the_library_blocks_start(qtbot, lib):
    win = build(qtbot)
    w = win.open_convert(_songs(win, 2))
    w.backup_dir = os.path.join(win.import_dest(), "backup")
    w._set_backup(True)
    assert not w.start_btn.isEnabled() and not w.warn.isHidden() and "inside the library" in w.warn.text()
    w._set_backup(False)
    assert w.start_btn.isEnabled() and w.warn.isHidden()
    win.close_convert_window()


def test_format_and_quality_are_remembered(qtbot, lib):
    win = build(qtbot)
    w = win.open_convert(_songs(win, 1))
    w._set_format("flac")
    w._set_quality("24")
    assert win.settings.get("convert_format") == "flac" and win.settings.get("convert_quality") == {"flac": {"bit_depth": 24}}
    assert "FLAC" in _result_lines(w)[0] or _result_lines(w)[0].endswith("FLAC")
    win.close_convert_window()


def test_settings_library_rows_for_convert(qtbot, lib):
    win = build(qtbot)
    win.open_settings("library")
    p = win.settings_panel()
    assert {"Convert: default format", "Convert: back up originals", "Backup folder"} <= {
        r.label.text() for r in p._rows["library"] if r.label is not None}
    assert win.settings.get("convert_backup") is True and win.settings.get("convert_format") == "aiff"
    p.controls["Convert: back up originals"].setChecked(False)
    assert win.settings.get("convert_backup") is False
    win.close_settings_window()


def test_convert_then_moum_deck_points_to_the_new_files(qtbot, lib, monkeypatch):
    """The whole path with the automatic re-pointing on (the default): Convert records the moves, then moum deck's
    rows are re-pointed to the converted files once moum deck is known to be closed."""
    monkeypatch.setattr(deck_sync, "_process_state", lambda: False)     # moum deck is not running (no PowerShell)
    win = build(qtbot)
    assert win.settings.get("deck_auto_relink")
    ts = _songs(win, 3)
    olds = [t.path for t in ts]
    news = [str(Path(p).with_suffix(".aiff")) for p in olds]
    w = win.open_convert(ts)
    w.start()

    def settled():
        win.wait_jobs()                     # the conversion, then the look and the write that follow it
        QApplication.processEvents()
        return w.state == "done" and not win.deck_relink.running and not win.pdb.pending_moves()

    qtbot.waitUntil(settled, timeout=15000)
    with sqlite3.connect(win.deck_db_path()) as c:
        paths = {r[0] for r in c.execute("SELECT rel_path FROM tracks")}
    assert {path_key(p) for p in news} <= {path_key(p) for p in paths}
    assert not {path_key(p) for p in olds} & {path_key(p) for p in paths}
