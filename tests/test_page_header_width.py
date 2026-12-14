"""The library page header keeps its title and count readable when the content area narrows (Up next open)."""
import pytest

from moum_player.ui.widgets import text_width
from test_ui_u1 import build, lib  # noqa: F401  (lib is a fixture)


@pytest.mark.parametrize("lang", ["en", "ja"])
@pytest.mark.parametrize("view", ["albums", "artists", "songs", "playlists"])
@pytest.mark.parametrize("size", [(1280, 800), (1180, 760)])
def test_heading_is_not_elided_with_queue_open(qtbot, lib, lang, view, size):
    win = build(qtbot, size=size)
    win.set_language(lang)
    win.set_queue_open(True)
    win.set_view(view)
    qtbot.wait(50)
    assert win.queue_panel.isVisible()
    h = win.page.heading
    f = h.font()
    for line in h.lines():
        assert h.width() >= text_width(line, f), (lang, view, size, h.lines(), h.width(), win.page.width())
    print(lang, view, size, h.lines(), h.width(), win.page.width())


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_search_placeholder_is_short_when_narrow_and_full_when_wide(qtbot, lib, lang):
    from moum_player.ui.i18n import tr

    win = build(qtbot, size=(1280, 800))
    win.set_language(lang)
    win.set_view("albums")
    sb = win.page.search_box
    full, short = tr("Search songs, artists, albums, key"), tr("Search")
    win.set_queue_open(False)
    qtbot.wait(50)
    assert sb.edit.placeholderText() == full
    win.set_queue_open(True)
    qtbot.wait(50)
    assert sb.edit.placeholderText() == short
    assert text_width(short, sb.edit.font()) <= sb.edit.width()          # never a clipped "..."
