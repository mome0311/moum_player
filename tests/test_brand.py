"""Brand assets: app icon from the mark, the dark splash artwork, LogoMark in the title bar, sidebar and
mini player, and the fallbacks when an asset is missing. Offscreen Qt, no real data."""
import pytest
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QApplication

from moum_player.ui import icons, theme
from moum_player.ui.splash import Splash, _art_pixmap
from moum_player.ui.widgets import LogoMark
from test_ui_u3 import build, lib  # noqa: F401  (fixtures / helper of the main-window tests)


@pytest.fixture(autouse=True)
def _fresh_caches():
    icons._logo_renderer.clear()
    icons._logo_cache.clear()
    yield
    icons._logo_renderer.clear()
    icons._logo_cache.clear()


def _is_old_disc(pm) -> bool:
    img = pm.toImage()
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    return c.name() == "#d4ccc3"                     # the old disc's ground-coloured centre dot


def test_assets_are_packaged(qapp):
    for n in ("logo_mark.svg", "splash_art.png", "splash_art@2x.png", "app_icon.ico", "app_icon_256.png"):
        assert (icons.ASSETS / n).is_file(), n
    pm = _art_pixmap(1.0)
    pm2 = _art_pixmap(2.0)
    assert (pm.width(), pm.height()) == (560, 340) and (pm2.width(), pm2.height()) == (1120, 680)


def test_app_icon_has_all_sizes_and_is_the_mark(qapp):
    ic = icons.app_icon()
    sizes = {s.width() for s in ic.availableSizes()}
    assert sizes == {16, 24, 32, 48, 64, 128, 256}
    pm = ic.pixmap(256, 256)
    assert not _is_old_disc(pm)
    img = pm.toImage()
    assert img.pixelColor(2, 2).alpha() == 0                       # transparent corner
    assert img.pixelColor(184, 184).name() == "#ffffff"          # the white play triangle (lower right)
    assert img.pixelColor(14, 128).name() == "#0b7f78"             # the teal body


def test_app_icon_falls_back_to_the_disc_without_the_asset(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(icons, "ASSETS", tmp_path)
    ic = icons.app_icon()
    assert not ic.isNull() and _is_old_disc(ic.pixmap(64, 64))
    assert icons.logo_pixmap(16) is None


def test_ico_is_valid_png_in_ico(qapp):
    import struct

    data = (icons.ASSETS / "app_icon.ico").read_bytes()
    assert struct.unpack("<HHH", data[:6]) == (0, 1, 7)
    got = [data[6 + 16 * i] or 256 for i in range(7)]
    assert got == [16, 24, 32, 48, 64, 128, 256]


@pytest.mark.parametrize("name", ["light", "dark"])
def test_splash_paints_the_dark_artwork_in_both_themes(qapp, name):
    theme.apply(name)
    try:
        sp = Splash()
        pm = sp.panel_image()
        d = pm.devicePixelRatio()
        img = pm.toImage()

        def at(x, y):
            return img.pixelColor(int(theme.px(x) * d), int(theme.px(y) * d))

        assert at(250, 20).name() == "#161514"                       # dark ground
        # the mark's teal body (left of the play triangle) at the delivered position (~30..125, 39..135)
        c = at(40, 85)
        assert abs(c.red() - 0x0b) < 30 and abs(c.green() - 0x7f) < 30 and abs(c.blue() - 0x78) < 30, c.name()
        # the live texts use the DARK palette whatever the theme is
        assert sp.step_label.color == theme.DARK["INK"] and sp.pct_label.color == theme.DARK["MUTE"]
        assert sp.bar.track == theme.DARK["WELL"] and sp.db_label.color == theme.DARK["MUTE"]
        sp.step("Checking 5 files", 0.5, db_state=None)
        assert theme.qc(sp.step_label.color).name() == theme.DARK["INK"]
        # the bar sits at y 241 (mock-up px), 5 px high
        assert sp.bar.geometry().y() == theme.px(56) + theme.px(241)
    finally:
        theme.apply("light")


def test_splash_without_artwork_still_paints(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(icons, "ASSETS", tmp_path)
    sp = Splash()
    img = sp.panel_image().toImage()
    assert img.pixelColor(img.width() // 2, 10).name() == "#161514"


def test_cached_splash_key_ignores_theme_and_is_bumped(qapp):
    from moum_player.ui import splash

    theme.apply("light")
    k1 = splash._cache_key(1.0)
    theme.apply("dark")
    try:
        assert splash._cache_key(1.0) == k1 and "theme" not in k1 and k1["art"] == splash.CACHE_ART
    finally:
        theme.apply("light")


def test_logomark_renders_and_falls_back(qapp, tmp_path, monkeypatch):
    w = LogoMark(30)
    w.show()
    img = w.grab().toImage()
    assert not _is_old_disc(w.grab())
    assert img.pixelColor(int(img.width() * 0.72), int(img.height() * 0.72)).name() == "#ffffff"
    monkeypatch.setattr(icons, "ASSETS", tmp_path)
    icons._logo_renderer.clear()
    w2 = LogoMark(30)
    w2.show()
    assert w2.grab().toImage().pixelColor(22, 22).name() != "#ffffff"      # the drawn disc


def test_logo_in_title_bar_sidebar_and_mini_player(qtbot, lib):  # noqa: F811
    win = build(qtbot)
    assert isinstance(win.menubar.logo, LogoMark) and win.menubar.logo.width() == theme.px(16)
    lk = win.sidebar.logo_mark
    assert isinstance(lk, LogoMark) and lk.accessibleName() == "moum player"
    assert lk.height() == theme.px(40) and lk.width() == theme.px(40)
    win.actions_by_name["mini"].trigger()
    assert isinstance(win.mini.logo, LogoMark) and win.mini.logo.width() == theme.px(14)
    QApplication.processEvents()
