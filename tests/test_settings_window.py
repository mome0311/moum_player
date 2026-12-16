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


def test_a_plain_message_is_written_in_the_settings_window_not_as_a_toast(qtbot, lib, monkeypatch):
    """U-19: the toast lives on the main window only; while Settings is in front a message is shown in its footer."""
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    assert not hasattr(sw, "toast")
    win.show_toast("Could not check for updates.", 5000)
    assert not win.toast.isVisible() and sw.panel.note.text() == "Could not check for updates."
    sw.panel._rest_note()
    assert sw.panel.note.text() == "Changes apply at once."
    calls = []
    win.show_toast("Removed", 9000, [("Undo", lambda: calls.append(1), True)])    # the button comes with it
    assert not win.toast.isVisible() and sw.panel.note.text() == "Removed" and len(sw.panel._say_buttons) == 1
    sw.panel._say_buttons[0].click()
    assert calls == [1] and sw.panel.note.text() == "Changes apply at once." and not sw.panel._say_buttons
    # a search takes over from a message: its sentence, in the normal colour
    win.show_toast("Could not check for updates.", 60000)
    sw.panel.search.edit.setText("zzzzqqq")
    assert sw.panel.note.text() == "No settings match “zzzzqqq”." and "color" not in sw.panel.note.styleSheet().replace(
        sw.panel._note_style or "", "")
    sw.panel._rest_note()                                       # the timer: back to the search's sentence, not the usual one
    assert sw.panel.note.text() == "No settings match “zzzzqqq”."
    sw.panel.search.edit.setText("")
    assert sw.panel.note.text() == "Changes apply at once."
    monkeypatch.setattr(sw, "isActiveWindow", lambda: False)
    win.show_toast("Second", 0)                                                   # Settings behind: the usual toast
    assert win.toast.isVisible() and win.toast.message == "Second"
    win.close_settings_window()


def test_track_change_hides_an_unplayable_toast(qtbot, lib):
    win = build(qtbot)
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert win.toast.isVisible()
    win._batch += 1                                             # a new song started after the notice
    win._on_event(("track",))
    assert not win.toast.isVisible()
    win.close()


def test_retry_unplayable_with_an_item_hides_the_toast(qtbot, lib):
    from moum_player.audio.queue import QueueItem

    win = build(qtbot)
    item = QueueItem(0, str(lib / "0.wav"), "Song 0")
    win.engine.queue.set_items([item], 0)
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert win.toast.isVisible()
    assert win.retry_unplayable(item) is True
    assert not win.toast.isVisible()
    win.close()


def test_a_band_button_runs_once_and_an_unplayable_notice_leaves_with_the_next_song(qtbot, lib, monkeypatch):
    win = build(qtbot)
    sw = _front_settings(win, monkeypatch)
    calls = []
    win.show_toast("Removed", 9000, [("Undo", lambda: calls.append(1), True)])
    b = sw.panel._say_buttons[0]
    b.click()
    assert calls == [1] and not b.isEnabled()
    b.click()                                                   # a second press (from code) does nothing
    assert calls == [1]
    win.show_unplayable("Cannot play", ffmpeg=False)
    assert sw.panel.note.text() == "Cannot play"
    win._batch += 1                                             # a new song started after the notice
    win._on_event(("track",))
    assert sw.panel.note.text() == "Changes apply at once."
    win.close_settings_window()
