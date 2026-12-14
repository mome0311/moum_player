"""Keep playing in the tray: a fake tray icon (the real one needs a desktop), the close button, the menu, a real quit."""
import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QSystemTrayIcon

from moum_player.audio.engine import PLAYING
from moum_player.ui import tray
from test_ui_u3 import build, lib  # noqa: F401


class FakeIcon(QObject):
    activated = Signal(object)
    made: list = []

    def __init__(self, icon=None, parent=None):
        super().__init__(parent)
        self.visible, self.menu, self.messages, self.tip = False, None, [], ""
        FakeIcon.made.append(self)

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False

    def isVisible(self):
        return self.visible

    def setContextMenu(self, m):
        self.menu = m

    def setToolTip(self, t):
        self.tip = t

    def showMessage(self, title, text, icon=None, ms=0):
        self.messages.append((title, text))


@pytest.fixture
def fake_tray(monkeypatch):
    FakeIcon.made = []
    monkeypatch.setattr(tray, "ICON_CLASS", FakeIcon)
    monkeypatch.setattr(tray, "system_tray_available", lambda: True)
    return FakeIcon


def _steps(win, monkeypatch):
    """Count how often the shutdown steps run."""
    n = []
    orig = win._shutdown_steps
    monkeypatch.setattr(win, "_shutdown_steps", lambda: (n.append(1), orig())[1])
    return n


def test_close_button_hides_to_the_tray_and_playback_continues(qtbot, lib, fake_tray, monkeypatch):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    icon = fake_tray.made[-1]
    assert icon.visible and win.tray.active
    steps = _steps(win, monkeypatch)
    win.toggle_play()                                   # starts the first song (or nothing); state is what it is
    state = win.engine.state
    win.close()
    assert not win.isVisible() and steps == [] and not win._shutdown_done
    assert win.engine.state == state
    assert len(icon.messages) == 1 and win.settings.get("tray_hint_shown") is True      # the one-time balloon
    win.restore_from_tray()
    win.close()
    assert len(icon.messages) == 1                      # only the first time
    win.quit_app()
    assert steps == [1]


def test_maximized_state_is_kept_through_the_tray(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.showMaximized()
    qtbot.waitUntil(lambda: win.isMaximized())
    win.set_setting("close_action", "tray")
    win.close()
    assert not win.isVisible() and win._tray_max is True
    win.restore_from_tray()
    assert win.isVisible() and win.isMaximized()
    win.hide_to_tray()
    win.quit_app()
    assert win.settings.get("start_maximized") is True      # remembered although it was hidden when quitting


def test_double_click_shows_the_window(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    win.hide_to_tray()
    assert not win.isVisible()
    fake_tray.made[-1].activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    assert not win.isVisible()                           # a single click does nothing
    fake_tray.made[-1].activated.emit(QSystemTrayIcon.ActivationReason.DoubleClick)
    assert win.isVisible()


def test_real_quit_paths_run_the_shutdown_once(qtbot, lib, fake_tray, monkeypatch):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    steps = _steps(win, monkeypatch)
    win.hide_to_tray()
    win.tray.items["quit"].trigger()                     # the tray's Exit, window hidden
    win.quit_app()
    win.close()
    assert steps == [1]


def test_exit_action_quits_even_with_the_tray_setting(qtbot, lib, fake_tray, monkeypatch):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    steps = _steps(win, monkeypatch)
    win.actions_by_name["exit"].trigger()
    assert steps == [1]


def test_close_with_quit_setting_quits_once(qtbot, lib, fake_tray, monkeypatch):
    win = build(qtbot)
    steps = _steps(win, monkeypatch)
    assert win.settings.get("close_action") == "quit" and not win.tray.active
    win.close()
    win.close()
    assert steps == [1]


def test_tray_setting_without_a_tray_still_quits(qtbot, lib, monkeypatch):
    monkeypatch.setattr(tray, "system_tray_available", lambda: False)
    win = build(qtbot)
    win.settings.set("close_action", "tray")             # e.g. a settings.json carried to a PC without a tray
    win.tray.sync()
    steps = _steps(win, monkeypatch)
    win.close()
    assert steps == [1] and not win.tray.active


def test_settings_row_disables_the_option_without_a_tray(qtbot, lib, monkeypatch):
    monkeypatch.setattr(tray, "system_tray_available", lambda: False)
    win = build(qtbot)
    win.open_settings("general")
    seg = win.settings_panel().controls["Close button"]
    assert "tray" in seg.disabled and seg.disabled["tray"]
    win.close_settings_window()
    monkeypatch.setattr(tray, "system_tray_available", lambda: True)
    win.open_settings("general")
    assert not win.settings_panel().controls["Close button"].disabled
    win.close_settings_window()


def test_menu_items_follow_the_moment(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    m = win.tray
    m.refresh_menu()
    assert m.items["window"].text() == "Hide window" and m.items["play"].text() == "Play"
    assert not m.items["now"].isEnabled() and m.items["now"].text() == "Nothing is playing"
    win.toggle_play()
    if win.engine.state == PLAYING:
        m.refresh_menu()
        assert m.items["play"].text() == "Pause" and m.items["now"].text().startswith("Now playing: ")
    win.hide_to_tray()
    m.refresh_menu()
    assert m.items["window"].text() == "Show window"
    m.items["window"].trigger()
    assert win.isVisible()
    texts = [a.text() for a in m.menu.actions() if not a.isSeparator()]
    assert texts[-1] == "Exit" and "Next" in texts and "Previous" in texts


def test_menu_actions_drive_the_player(qtbot, lib, fake_tray, monkeypatch):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    calls = []
    monkeypatch.setattr(win, "next_track", lambda: calls.append("next"))
    monkeypatch.setattr(win, "previous_track", lambda: calls.append("prev"))
    monkeypatch.setattr(win, "toggle_play", lambda: calls.append("toggle"))
    win.tray.close()
    win.tray.sync()
    for k in ("next", "previous", "play"):
        win.tray.items[k].trigger()
    assert calls == ["next", "prev", "toggle"]


def test_mini_player_goes_with_the_window_and_comes_back_full(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    win.show_mini()
    assert win.mini.isVisible() and win.is_window_shown()
    win.hide_to_tray()
    assert not win.mini.isVisible() and not win.isVisible() and not win.is_window_shown()
    win.show_mini()
    win.restore_from_tray()                              # mini on screen: "Show window" opens the full player
    assert win.isVisible() and not win.mini.isVisible()


def test_turning_the_setting_off_removes_the_icon(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    icon = fake_tray.made[-1]
    win.set_setting("close_action", "quit")
    assert not icon.visible and not win.tray.active


def test_start_in_tray(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.hide()
    assert win.start_in_tray() is False                  # no tray icon: the caller minimizes instead
    win.set_setting("close_action", "tray")
    assert win.start_in_tray() is True


def test_real_menu_builds_with_the_real_class(qtbot, lib):
    win = build(qtbot)
    m = win.tray.build_menu()
    assert [a.text() for a in m.actions() if not a.isSeparator()][-1] == "Exit"
    assert Qt is not None
    m.deleteLater()


def test_side_window_closing_does_not_end_the_app_and_quit_runs_shutdown_once(qtbot, lib, fake_tray, monkeypatch):
    from PySide6.QtWidgets import QApplication

    win = build(qtbot)
    win.set_setting("close_action", "tray")
    assert QApplication.instance().quitOnLastWindowClosed() is False
    steps = _steps(win, monkeypatch)
    win.hide_to_tray()
    win._about_to_quit()                                 # the app ends while hidden (logoff): still shut down
    win._about_to_quit()
    win.quit_app()
    assert steps == [1]
    win.set_setting("close_action", "quit")
    assert QApplication.instance().quitOnLastWindowClosed() is True


def test_announce_uses_a_balloon_while_hidden(qtbot, lib, fake_tray):
    win = build(qtbot)
    win.set_setting("close_action", "tray")
    icon = fake_tray.made[-1]
    assert win.announce("hello") is True
    win.hide_to_tray()
    n = len(icon.messages)
    assert win.announce("3 songs") is False and len(icon.messages) == n + 1
