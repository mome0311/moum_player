"""Drag the borders between the sidebar, the list and Up next: handles, limits, saved widths, double-click
reset, display size, auto-hide of Up next, no overlaps. Offscreen Qt, synthetic data in tmp."""
import json

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from moum_player import paths
from moum_player.settings import DEFAULTS, Settings
from moum_player.ui import theme
from moum_player.ui.main_window import QUEUE_MIN_WINDOW
from moum_player.ui.panel_handle import CONTENT_MIN, QUEUE_RANGE, SIDEBAR_RANGE, PanelHandle
from moum_player.ui.theme import px
from test_layout_overlap import scan
from test_ui_u1 import build, lib  # noqa: F401  (lib is a fixture)


def drag(handle, dx, steps=3):
    """Press the middle of `handle`, move the mouse dx px (global x, whatever the handle does meanwhile), release."""
    g0 = handle.mapToGlobal(handle.rect().center())
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())
    for i in range(1, steps + 1):
        local = handle.mapFromGlobal(QPoint(g0.x() + round(dx * i / steps), g0.y()))
        QTest.mouseMove(handle, local)
        QApplication.processEvents()
    local = handle.mapFromGlobal(QPoint(g0.x() + dx, g0.y()))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=local)
    QApplication.processEvents()


def saved(win, key):
    return json.loads(paths.settings_path().read_text(encoding="utf-8"))[key]


def test_handles_exist_and_sit_in_the_gaps(qtbot, lib):
    win = build(qtbot)
    hs, hq = win.handle_sidebar, win.handle_queue
    assert isinstance(hs, PanelHandle) and isinstance(hq, PanelHandle)
    assert hs.isVisible() and hq.isVisible()
    assert hs.width() >= 8 and hs.width() == px(16)
    assert hs.geometry().left() == win.sidebar.geometry().right() + 1
    assert win.page.geometry().left() == hs.geometry().right() + 1
    assert hq.geometry().left() == win.page.geometry().right() + 1
    assert hs.cursor().shape() == Qt.CursorShape.SplitHCursor
    assert win.sidebar.width() == 232 and win.queue_panel.width() == 320     # the defaults


def test_drag_changes_widths_within_limits(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 60)
    assert win.sidebar.width() == 292 and win.settings.get("sidebar_width") == 292
    drag(win.handle_sidebar, 500)                                              # far past the maximum
    assert win.sidebar.width() == SIDEBAR_RANGE[1]
    drag(win.handle_sidebar, -180)                                             # 360 -> 180: the narrowest full sidebar
    assert win.sidebar.width() == SIDEBAR_RANGE[0] and not win.sidebar_collapsed()
    # the queue is on the right: dragging left widens it
    drag(win.handle_queue, -50)
    assert win.queue_panel.width() == 370
    drag(win.handle_queue, -900)
    assert win.queue_panel.width() == QUEUE_RANGE[1]
    drag(win.handle_queue, 900)
    assert win.queue_panel.width() == QUEUE_RANGE[0]
    # the list always keeps its minimum
    drag(win.handle_sidebar, 900)
    drag(win.handle_queue, -900)
    assert win.page.width() >= px(CONTENT_MIN)


def test_widths_are_saved_and_restored(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 40)
    drag(win.handle_queue, -30)
    assert saved(win, "sidebar_width") == 272 and saved(win, "queue_width") == 350
    win.close()
    win2 = build(qtbot, Settings())
    win2.set_queue_open(True)                       # the queue starts closed (review U-4); its width was kept
    assert win2.sidebar.width() == 272 and win2.queue_panel.width() == 350


def test_settings_validate_widths(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"sidebar_width": 9999, "queue_width": "x"}), encoding="utf-8")
    s = Settings(p)
    assert s.get("sidebar_width") == 360 and s.get("queue_width") == DEFAULTS["queue_width"] == 320
    p.write_text(json.dumps({"sidebar_width": 10, "queue_width": 10}), encoding="utf-8")
    s = Settings(p)
    assert (s.get("sidebar_width"), s.get("queue_width")) == (180, 240)


def test_double_click_resets_to_default(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 80)
    drag(win.handle_queue, -80)
    assert win.sidebar.width() == 312 and win.queue_panel.width() == 400
    QTest.mouseDClick(win.handle_sidebar, Qt.MouseButton.LeftButton, pos=win.handle_sidebar.rect().center())
    assert win.sidebar.width() == 232 and saved(win, "sidebar_width") == 232
    assert win.queue_panel.width() == 400
    QTest.mouseDClick(win.handle_queue, Qt.MouseButton.LeftButton, pos=win.handle_queue.rect().center())
    assert win.queue_panel.width() == 320 and saved(win, "queue_width") == 320


def test_zoom_scales_stored_widths(qtbot, lib):
    win = build(qtbot, size=(1900, 1000))
    drag(win.handle_sidebar, 40)                                               # 272 logical
    win.set_zoom(125)
    QApplication.processEvents()
    assert win.sidebar.width() == px(272) == 340
    assert win.settings.get("sidebar_width") == 272                            # stored at 100 %
    drag(win.handle_sidebar, 25)                                               # 25 device px = 20 logical
    assert win.settings.get("sidebar_width") == 292 and win.sidebar.width() == px(292)
    win.set_zoom(100)
    assert win.sidebar.width() == 292
    win.set_zoom(80)
    assert win.sidebar.width() == px(292)


def test_queue_still_hides_when_narrow_and_handle_goes_with_it(qtbot, lib):
    win = build(qtbot)
    win.resize(QUEUE_MIN_WINDOW - 60, 800)
    qtbot.waitUntil(lambda: not win.queue_panel.isVisible(), timeout=2000)
    QApplication.processEvents()
    assert not win.handle_queue.isVisible() and win.handle_sidebar.isVisible()
    assert win.page.geometry().right() + 1 + px(16) == win.centralWidget().width()
    win.resize(1440, 900)
    qtbot.waitUntil(lambda: win.queue_panel.isVisible() and win.handle_queue.isVisible(), timeout=2000)


def test_window_resize_gives_the_extra_to_the_list(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 30)
    w0 = win.page.width()
    win.resize(1700, 900)
    QApplication.processEvents()
    assert win.sidebar.width() == 262 and win.queue_panel.width() == 320
    assert win.page.width() == w0 + 260


def test_narrow_window_squeezes_the_panels_but_keeps_the_list_usable(qtbot, lib):
    win = build(qtbot)
    drag(win.handle_sidebar, 500)
    drag(win.handle_queue, -500)
    win.resize(1200, 800)
    QApplication.processEvents()
    assert win.page.width() >= px(CONTENT_MIN)
    assert win.sidebar.width() >= px(SIDEBAR_RANGE[0]) and win.queue_panel.width() >= px(QUEUE_RANGE[0])
    assert win.settings.get("sidebar_width") == 360                            # the preference is not lost


def test_hover_and_drag_state_painted(qtbot, lib):
    win = build(qtbot)
    h = win.handle_sidebar

    def line_colour():
        img = h.grab().toImage()
        return img.pixelColor(img.width() // 2, img.height() // 2)

    assert line_colour().alpha() == 0 or line_colour() != theme.qc("GROOVE")       # invisible until hover
    h._hover = True
    h.update()
    assert line_colour() == theme.qc("GROOVE")
    QTest.mousePress(h, Qt.MouseButton.LeftButton, pos=h.rect().center())
    assert line_colour() == theme.qc("ACC")
    QTest.mouseRelease(h, Qt.MouseButton.LeftButton, pos=h.rect().center())


@pytest.mark.parametrize("zoom", (100, 125))
def test_no_overlaps_with_moved_panels(qtbot, lib, zoom):
    win = build(qtbot, size=(1920, 1000))
    win.set_zoom(zoom)
    out = set()
    for ds, dq in ((-100, 100), (200, -300), (0, 0)):
        drag(win.handle_sidebar, ds)
        drag(win.handle_queue, dq)
        for nm, go in (("songs", lambda: win.set_view("songs")), ("albums", lambda: win.set_view("albums")),
                       ("artists", lambda: win.set_view("artists")), ("playlists", lambda: win.set_view("playlists"))):
            go()
            QApplication.processEvents()
            scan(win.centralWidget(), f"z{zoom} {ds},{dq} {nm}", out)
    assert not out, "\n".join(sorted(out))


def test_sidebar_reaches_its_maximum_while_up_next_is_hidden(qtbot, lib):
    win = build(qtbot, size=(1100, 800))
    qtbot.waitUntil(lambda: not win.queue_panel.isVisible(), timeout=2000)
    drag(win.handle_sidebar, 500)
    assert win.sidebar.width() == SIDEBAR_RANGE[1]
    win.resize(1440, 900)
    win.set_queue_open(False)
    QApplication.processEvents()
    drag(win.handle_sidebar, -900)
    drag(win.handle_sidebar, 900)
    assert win.sidebar.width() == SIDEBAR_RANGE[1]
    win.set_queue_open(True)
    QApplication.processEvents()
    assert win.queue_panel.width() == 320
