"""Menus opened next to a screen's left / top edge (the File menu of a maximized window) must stay on that
screen: the shadow room is trimmed instead of putting the menu window's top-left on the neighbouring
monitor. Offscreen Qt (one screen at 0,0)."""
from PySide6.QtCore import QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from moum_player.ui.theme import px
from moum_player.ui.widgets import PopupMenu, add_action


def _menu(qtbot):
    m = PopupMenu("bar")
    qtbot.addWidget(m)
    for t in ("Add folder...", "Add files...", "Settings..."):
        add_action(m, t)
    return m


def _panel_top_left(m) -> QPoint:
    r = m.panel_rect()
    return m.mapToGlobal(QPoint(round(r.left()), round(r.top())))


def test_menu_at_screen_corner_stays_on_screen(qtbot):
    g = QGuiApplication.primaryScreen().geometry()
    anchor = QPoint(g.left() + 4, g.top() + 6)              # a File menu at the very left of a maximized window
    m = _menu(qtbot)
    m.popup_at(anchor)
    qtbot.waitUntil(m.isVisible)
    QApplication.processEvents()
    assert m.pos().x() >= g.left() and m.pos().y() >= g.top()
    assert QGuiApplication.screenAt(m.pos()) is QGuiApplication.primaryScreen()
    assert _panel_top_left(m) == anchor                     # the panel still sits exactly under the anchor
    m.close()


def test_menu_away_from_edges_keeps_full_shadow(qtbot):
    g = QGuiApplication.primaryScreen().geometry()
    anchor = QPoint(g.left() + 400, g.top() + 300)
    m = _menu(qtbot)
    m.popup_at(anchor)
    qtbot.waitUntil(m.isVisible)
    QApplication.processEvents()
    assert m.pos().x() == anchor.x() - px(m.shadow_m)       # full shadow margin on the left
    assert _panel_top_left(m) == anchor
    m.close()
