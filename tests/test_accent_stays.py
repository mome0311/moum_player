"""The key colour (teal) must stay the theme constant: painting never changes the shared colour cache."""
import pytest

from PySide6.QtGui import QColor

from moum_player.ui import theme
from moum_player.ui.widgets import IconButton, Slider, Toggle


def centre_pixel(w):
    img = w.grab().toImage()
    return QColor(img.pixel(img.width() // 2, img.height() // 2))


@pytest.mark.parametrize("name", ["light", "dark"])
def test_seek_bar_loop_band_does_not_dim_the_accent(qtbot, name):
    theme.apply(name)
    play = IconButton("", 44, 20, "acc")
    tog = Toggle(True)
    sl = Slider()
    for w in (play, tog, sl):
        qtbot.addWidget(w)
        w.show()
    sl.resize(300, 20)
    before = centre_pixel(play).name()
    assert before == theme.ACC
    sl.set_marks([(10.0, "#ff0000", "A")], [(5.0, 20.0)])
    sl.set_mark_length(100.0)
    sl.grab()                                    # paints the loop band (the old code changed qc("ACC") here)
    assert theme.qc("ACC").alpha() == 255
    assert theme.qc("ACC").name() == theme.ACC
    assert centre_pixel(play).name() == theme.ACC
    assert centre_pixel(play).alpha() == 255
    # the toggle track (left edge region, away from the knob) is the accent too
    img = tog.grab().toImage()
    c = QColor(img.pixel(int(img.width() * 0.2), img.height() // 2))
    assert c.name() == theme.ACC and c.alpha() == 255


def test_qc_returns_copies():
    c = theme.qc("ACC")
    c.setAlphaF(0.1)
    assert theme.qc("ACC").alpha() == 255
