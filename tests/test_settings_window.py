"""The Settings window: a separate top-level window with icon tabs, one instance, changes apply at once,
the last tab and the window's place are remembered. Offscreen Qt, synthetic data in tmp."""
from PySide6.QtCore import QRect, QPoint, QSize, Qt
from PySide6.QtWidgets import QApplication

from moum_player.settings import Settings
from moum_player.ui import theme
from moum_player.ui.settings_panel import SECTIONS, TAB_ICONS
from test_ui_u3 import build, lib  # noqa: F401  (lib is a fixture)


def test_opens_as_a_separate_top_level_window_and_only_one(qtbot, lib):
    win = build(qtbot)
    win.open_settings()
    sw = win._settings_win
    assert sw is not None and sw.isWindow() and sw.isVisible() and sw.parent() is None
    assert win.overlay is None                                   # not an overlay inside the main window
    win.open_settings("library")
    win.actions_by_name["settings"].trigger()
    win.sidebar.settings_btn.click()
    assert win._settings_win is sw and sw.panel.section == "library"
    assert len([w for w in QApplication.topLevelWidgets() if type(w).__name__ == "SettingsWindow"]) == 1
    win.close_settings_window()


def test_every_tab_has_an_icon_and_a_label_and_rows(qtbot, lib):
    win = build(qtbot)
    win.open_settings()
    p = win.settings_panel()
    assert [k for k, _l in SECTIONS] == list(p.nav) == ["general", "playback", "library", "import", "convert",
                                                       "deck", "tags", "online", "export", "advanced"]
    for key, label in SECTIONS:
        b = p.nav[key]
        assert b.text() == label and b.icon == TAB_ICONS[key]
        img = b.grab().toImage()                                 # the icon is really drawn (not an empty tab)
        ink = {img.pixelColor(x, y).rgb() for x in range(0, img.width(), 2) for y in range(8, 40, 2)}
        assert len(ink) > 1, key
        assert p._rows[key], key
    win.close_settings_window()


def test_a_toggle_on_a_tab_changes_the_setting_at_once(qtbot, lib):
    win = build(qtbot)
    win.open_settings("tags")
    p = win.settings_panel()
    p.controls["Write changes into the music files"].setChecked(False)
    assert Settings().get("write_tags") is False
    p.nav["online"].click()
    p.controls["Look up covers and tags online"].setChecked(False)
    assert Settings().get("online_lookup") is False
    p.nav["deck"].click()
    p.controls["Show cue points"].setChecked(False)
    assert Settings().get("show_cues") is False
    p.controls["Estimate missing BPM"].setChecked(False)
    assert Settings().get("analyze_bpm") is False
    win.close_settings_window()


def test_last_tab_and_window_place_are_remembered(qtbot, lib):
    win = build(qtbot)
    win.open_settings()
    sw = win._settings_win
    sw.panel.nav["export"].click()
    assert Settings().get("settings_section") == "export"
    sw.move(QPoint(40, 50))
    sw.resize(sw.width() + 30, sw.height() + 20)
    g = sw.geometry()
    sw.close()                                                   # Close / Esc / the title bar's x
    QApplication.processEvents()
    assert win._settings_win is None
    assert Settings().get("settings_window_geom") == [g.x(), g.y(), g.width(), g.height()]
    win.open_settings()                                          # no section: the last one
    sw2 = win._settings_win
    assert sw2 is not sw and sw2.panel.section == "export"
    # the remembered size, held to the screen and to the window's smallest size (10 tabs need about 860 px)
    av = (win.screen() or QApplication.primaryScreen()).availableGeometry()
    want = QSize(g.width(), g.height()).boundedTo(QSize(av.width(), av.height())).expandedTo(sw2.minimumSizeHint())
    assert (sw2.width(), sw2.height()) == (want.width(), want.height())
    win.close_settings_window()


def test_close_button_and_escape_close_it(qtbot, lib):
    win = build(qtbot)
    win.open_settings()
    win.settings_panel().done_btn.click()
    QApplication.processEvents()
    assert win._settings_win is None
    win.open_settings()
    qtbot.keyClick(win._settings_win, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert win._settings_win is None


def test_stays_open_across_theme_change_and_fits_in_both_themes(qtbot, lib):
    win = build(qtbot)
    win.open_settings("general")
    win.settings_panel().controls["Theme"].changed.emit("dark")
    QApplication.processEvents()
    p = win.settings_panel()
    assert theme.is_dark() and p is not None and p.section == "general"
    sw = win._settings_win
    assert sw.minimumSizeHint().width() <= sw.width()
    # no tab is wider than its slot: all eight fit side by side
    r = [QRect(b.mapTo(p, QPoint(0, 0)), b.size()) for b in p.nav.values()]
    assert all(not a.intersects(b) for i, a in enumerate(r) for b in r[i + 1:])
    assert all(QRect(0, 0, p.width(), p.height()).contains(a) for a in r)
    win.close_settings_window()


def _front_settings(win, monkeypatch):
    win.open_settings()
    sw = win._settings_win
    monkeypatch.setattr(sw, "isActiveWindow", lambda: True)     # offscreen has no real focus
    return sw


def test_toast_mirror_survives_settings_closing(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    calls = []
    win.show_toast("Removed", 0, [("Undo", lambda: calls.append(1), True)])
    assert sw.toast.isVisible()
    sw.close()
    qtbot.wait(50)
    win.toast.button("Undo").click()
    assert calls == [1] and not win.toast.isVisible()


def test_toast_button_on_either_copy_hides_both_and_runs_once(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    for which in ("settings", "main"):
        calls = []
        win.show_toast("Removed", 0, [("Undo", lambda: calls.append(1), True)])
        assert win.toast.isVisible() and sw.toast.isVisible()
        (sw.toast if which == "settings" else win.toast).button("Undo").click()
        assert calls == [1] and not win.toast.isVisible() and not sw.toast.isVisible()
    # a toast shown before Settings opened is wrapped too: Undo on either copy runs it once
    win.close_settings_window()
    calls = []
    win.show_toast("Removed", 0, [("Undo", lambda: calls.append(1), True)])
    sw = _front_settings(win, monkeypatch)
    assert sw.toast.isVisible() and sw.toast.message == "Removed"
    sw.toast.button("Undo").click()
    assert calls == [1] and not win.toast.isVisible() and not sw.toast.isVisible()
    win.close_settings_window()


def test_no_stale_settings_toast_copy(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    win.show_toast("First", 0)
    assert sw.toast.message == "First"
    monkeypatch.setattr(sw, "isActiveWindow", lambda: False)
    win.show_toast("Second", 0)                                 # shown while Settings is inactive
    assert not sw.toast.isVisible()
    monkeypatch.setattr(sw, "isActiveWindow", lambda: True)
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert sw.toast.isVisible() and sw.toast.message == "Cannot play"
    win.retry_unplayable()                                      # no item: nothing to hide
    win._hide_toasts()
    win.show_unplayable("Cannot play", ffmpeg=False)
    win._ffmpeg_installed("x")
    assert not win.toast.isVisible() and not sw.toast.isVisible()
    win.close_settings_window()


def _click_body(toast):
    from PySide6.QtTest import QTest

    m = toast._m
    QTest.mouseClick(toast, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(toast.width() // 2, toast.height() // 2))
    assert m > 0


def test_body_click_on_either_copy_hides_both(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    for which in ("settings", "main"):
        win.show_toast("Hello", 0)
        assert win.toast.isVisible() and sw.toast.isVisible()
        _click_body(sw.toast if which == "settings" else win.toast)
        assert not win.toast.isVisible() and not sw.toast.isVisible()
    win.close_settings_window()


def test_track_change_hides_the_settings_copy_of_an_unplayable_toast(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert sw.toast.isVisible()
    win.toast.hide()                                            # only the Settings copy is left on screen
    win._batch += 1                                             # a new song started after the notice
    win._on_event(("track",))
    assert not win.toast.isVisible() and not sw.toast.isVisible()
    win.close_settings_window()


def test_retry_unplayable_with_an_item_hides_both_copies(qtbot, lib, monkeypatch):
    from moum_player.audio.queue import QueueItem

    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    item = QueueItem(0, str(lib / "0.wav"), "Song 0")
    win.engine.queue.set_items([item], 0)
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert win.toast.isVisible() and sw.toast.isVisible()
    assert win.retry_unplayable(item) is True
    assert not win.toast.isVisible() and not sw.toast.isVisible()
    win.close_settings_window()


def test_overdue_toast_timer_gives_the_copy_a_finite_timeout(qtbot, lib, monkeypatch):
    win = build(qtbot)
    win.open_settings()
    sw = win._settings_win
    win.show_toast("Hello", 5000)                               # Settings is not in front: no copy yet
    assert not sw.toast.isVisible()
    monkeypatch.setattr(win.toast.timer, "remainingTime", lambda: 0)    # overdue: 0 must not mean "stay"
    win.open_settings()
    assert sw.toast.isVisible() and sw.toast.timer.isActive()
    win.close_settings_window()
