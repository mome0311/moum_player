"""Window buttons: the maximise button shows "restore down" (and says so) while the window is maximised; the native
frame's dark-mode call is safe without a window handle. Offscreen Qt."""
from PySide6.QtWidgets import QApplication, QWidget

from moum_player.platform.win_frame import WinFrame
from moum_player.ui import i18n
from moum_player.ui.widgets import WindowButton


def test_max_button_tooltip_follows_the_window_state(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    b = WindowButton("max", host)
    host.resize(200, 80)
    host.show()
    qtbot.waitExposed(host)
    b.grab()                                                # paints: normal state
    assert b.toolTip() == i18n.tr("Maximise")
    host.showMaximized()
    QApplication.processEvents()
    b.grab()                                                # paints the restore glyph
    assert b.toolTip() == i18n.tr("Restore down")


def test_restore_down_has_japanese():
    old = i18n.language()
    i18n.set_language("ja")
    try:
        assert i18n.tr("Restore down") == "元のサイズに戻す"
    finally:
        i18n.set_language(old)


def test_long_field_text_shows_its_start(qtbot):
    from moum_player.ui.widgets import field

    e = field("Sympathy is a knife (feat. Ariana Grande) - a very long title that does not fit")
    qtbot.addWidget(e)
    assert e.cursorPosition() == 0                          # the beginning is visible, not the tail
    e.setText("Another long title (feat. Someone) that is much wider than the field")
    assert e.cursorPosition() == 0


def test_set_dark_without_a_window_is_harmless():
    f = WinFrame(window=None, caption_at=lambda p: None)
    f.set_dark(True)                                        # no hwnd yet: just remembered
    assert f._dark is True
