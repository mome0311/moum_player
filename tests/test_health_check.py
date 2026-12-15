"""The library health check: what it counts (pure), the schedule rule, the sidebar pill, the panel's
buttons into the clean-up tools, the toast only when there is more than last time, nothing changed.
Offscreen Qt, tmp data only."""
import datetime
import hashlib
import shutil

from moum_player.library import health_check
from moum_player.library.health_check import HealthReport, edge_hash
from moum_player.library.models import AlbumInfo, Track
from moum_player.library.player_db import LibRow
from moum_player.settings import Settings
from moum_player.ui import health_check_ui
from synth import write_audio
from test_ui_u2 import build, lib  # noqa: F401  (fixture)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_counts_without_changing_anything(tmp_path):
    a = write_audio(tmp_path / "a.wav", 8000 * 2, 8000, value=0.05)
    b = tmp_path / "copy of a.wav"
    shutil.copy2(a, b)
    c = write_audio(tmp_path / "c.wav", 8000 * 3, 8000, value=0.2)
    before = {p.name: sha(p) for p in tmp_path.glob("*.wav")}
    tracks = [
        Track(id=1, path=str(a), title="One", artist="Porter Robinson", album="Nurture", duration=2.0),
        Track(id=2, path=str(b), title="One (copy)", artist="porter robinson", album="Nurture", duration=2.0),
        Track(id=3, path=str(c), title="ƒeƒXƒg", artist="‰ÌŽè", album="X", duration=3.0),   # garbled (SJIS as cp1252)
    ]
    own = [LibRow(path=str(tmp_path / "gone.flac"), title="Gone")]
    albums = [AlbumInfo("Nurture", "Porter Robinson", None, tracks[:2]), AlbumInfo("X", "", None, tracks[2:])]
    r = health_check.run(tracks, own, albums)
    assert (r.missing, r.duplicates, r.variants, r.songs, r.albums) == (1, 1, 1, 3, 2)
    assert r.garbled == 1 and r.no_cover == 2 and r.total == 6 and not r.cancelled
    assert edge_hash(str(a)) == edge_hash(str(b)) != edge_hash(str(c))
    assert {p.name: sha(p) for p in tmp_path.glob("*.wav")} == before
    # a stored result comes back; junk does not
    assert HealthReport.from_dict(r.to_dict()).counts() == r.counts()
    assert HealthReport.from_dict({}) is None and HealthReport.from_dict("x") is None
    # cancelled early: nothing counted as done
    assert health_check.run(tracks, own, albums, cancelled=lambda: True).cancelled


def test_due_rule(qtbot, lib):
    win = build(qtbot)
    assert health_check_ui.due(win)                                 # never checked
    now = datetime.datetime.now()
    win.settings.set("health_last", HealthReport(checked_at=now.isoformat(timespec="seconds")).to_dict())
    assert not health_check_ui.due(win)
    old = now - datetime.timedelta(hours=25)
    win.settings.set("health_last", HealthReport(checked_at=old.isoformat(timespec="seconds")).to_dict())
    assert health_check_ui.due(win)
    win.settings.set("health_check", False)
    assert not health_check_ui.due(win) and health_check_ui.maybe_run(win) is None


def test_check_pill_panel_and_tools(qtbot, lib, deck_db_path, monkeypatch):
    deck_before = sha(deck_db_path)
    music_before = {p.name: sha(p) for p in lib.glob("*.wav")}
    win = build(qtbot)
    pill = win.health_pill
    assert pill.isVisible() and pill.label == "Library check · not yet"
    shown = []
    monkeypatch.setattr(win, "show_toast", lambda text, *a, **k: shown.append((text, k.get("actions"))))
    job = health_check_ui.run_check(win)                            # a scheduled one
    assert job is not None and health_check_ui.run_check(win) is None   # one at a time
    assert pill.label == "Library check · checking…"
    win.wait_jobs()
    r = health_check_ui.last_report(win)
    assert r is not None and r.duplicates >= 1                      # the test files are identical copies
    assert pill.label == f"Library check · {r.total:,} to look at"
    assert Settings().get("health_last")["duplicates"] == r.duplicates     # kept for the next start
    assert shown and shown[-1][1] and shown[-1][1][0][0] == "Show"  # more than before: a toast with Show

    # the same result again: no new toast
    shown.clear()
    health_check_ui.run_check(win)
    win.wait_jobs()
    assert not shown

    # the panel: counts, Open… into the tool, Close
    calls = []
    monkeypatch.setattr(win, "open_duplicates", lambda *a: calls.append("dupes"))
    panel = health_check_ui.open_panel(win)
    assert win.overlay is not None and panel.buttons["duplicates"].isEnabled()
    assert not panel.buttons["missing"].isEnabled()                # nothing missing in this library
    win.grab()
    panel.buttons["duplicates"].click()
    assert calls == ["dupes"] and win.overlay is None

    # survives a shell rebuild (zoom) and can be turned off
    win.set_zoom(110)
    assert win.health_pill.label == f"Library check · {r.total:,} to look at"
    health_check_ui.set_enabled(win, False)
    assert not win.health_pill.isVisible() and Settings().get("health_check") is False
    win.close()
    assert sha(deck_db_path) == deck_before
    assert {p.name: sha(p) for p in lib.glob("*.wav")} == music_before


def test_settings_row_check_now(qtbot, lib):
    win = build(qtbot)
    win.open_settings("tags")
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    btn = win.settings_panel().controls["Check now"]
    btn.click()
    assert isinstance(win.overlay.panel, health_check_ui.HealthPanel)
    assert not win.overlay.panel.check_btn.isEnabled()             # checking…
    win.wait_jobs()
    assert win.overlay.panel.check_btn.isEnabled() and health_check_ui.last_report(win) is not None
