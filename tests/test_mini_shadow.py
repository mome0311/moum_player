"""The mini player's shadow fits inside its window: the window leaves blur - y above the panel, blur at the sides and
blur + y below (the shadow was cut off at the sides and the bottom with one 44 px margin). Offscreen Qt."""
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import mini_player
from moum_player.ui.theme import pxf
from test_ui_u1 import build, lib  # noqa: F401  (lib is a fixture)


def test_mini_player_window_leaves_room_for_the_whole_shadow(qtbot, lib):
    win = build(qtbot)
    win.show_mini()
    mp = win.mini
    qtbot.waitUntil(mp.isVisible)
    y, blur = mini_player.SHADOW[0], mini_player.SHADOW[1]
    r = mp.panel_rect()
    w, h = mp.width(), mp.height()
    assert r.top() >= pxf(blur - y) - 1                      # above: the shadow is moved down by y
    assert r.left() >= pxf(blur) - 1 and w - r.right() >= pxf(blur) - 1
    assert h - r.bottom() >= pxf(blur + y) - 1               # below: blur plus the offset
    img = mp.panel_image()
    assert abs(img.width() / img.devicePixelRatio() - r.width()) <= 1
    win.show_full()
