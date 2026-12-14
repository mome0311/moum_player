"""Rebuilding a widget list must not leave the old widgets painted: deleteLater() alone keeps them visible until
the event loop runs (ghost / doubled text). Each test rebuilds twice WITHOUT processing events and checks that every
label is visible exactly once."""
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QWidget

from fake_cd import FakeBackend, FakeFetcher, release_json, small_toc
from moum_player.library import cd_meta
from moum_player.library.cover_fetch import AlbumNeed, CoverCandidate
from moum_player.library.tag_suggest import Suggestion
from moum_player.ui.online_panels import _AlbumRow, _SongRow
from moum_player.ui.widgets import Toast
from moum_player.ui.write_tags_panel import WriteTagsPanel
from test_cd_import import build, deck, open_window  # noqa: F401  (deck is a fixture)


def shown(w: QWidget) -> bool:
    """Drawn now (isVisible) or about to be: a child just added to a visible parent is shown by a queued event, so
    isVisible() is still False for it; an old widget that was only deleteLater()'d is still isVisible()."""
    if w.isVisible():
        return True
    p = w
    while p is not None:                                  # hidden itself, or inside a widget that was hidden
        if p.isHidden() and p.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
            return False
        p = p.parentWidget()
    return True


def visible_labels(root: QWidget, text: str) -> int:
    return sum(1 for lb in root.findChildren(QLabel) if shown(lb) and lb.text() == text)


def visible_of_type(root: QWidget, cls) -> int:
    return sum(1 for w in root.findChildren(cls) if shown(w))


def test_cd_import_pill_rebuilds_leave_one_pill_each(qtbot, deck, monkeypatch):
    toc = small_toc(3, secs=2)
    win = build(qtbot, FakeBackend(toc))
    w = open_window(qtbot, win, FakeFetcher(release_json(cd_meta.disc_id(toc), toc, n=2)), monkeypatch)
    pill = type(w.format_pill)
    base = visible_of_type(w, pill)
    for fill in (w._fill_format_pill, w._fill_drive_pill, w._fill_release_pill):
        fill()
        fill()                                            # no event loop in between
        assert visible_of_type(w, pill) == base           # one pill per slot, no ghosts of the old ones
    assert len(w.releases) == 2 and base >= 3
    w.close()


def test_cover_row_rebuilds_show_each_thumb_and_skip_once(qtbot):
    row = _AlbumRow(AlbumNeed("k", "Album", "Artist"))
    qtbot.addWidget(row)
    row.show()
    cands = [CoverCandidate("itunes", "u1", "t1", title="A"), CoverCandidate("itunes", "u2", "t2", title="B")]
    row.set_candidates(cands)
    row.set_candidates(cands)
    assert visible_of_type(row, type(row.thumbs[0])) == 2
    assert row.skip.isVisible() and row.pics.indexOf(row.skip) >= 0
    row.set_candidates([])                                # the Skip chip leaves the layout: it must not stay drawn
    assert not row.skip.isVisible() and row.thumbs == []
    count = []
    row.changed.connect(lambda: count.append(1))
    row.set_candidates(cands)
    count.clear()
    row.thumbs[1].setChecked(True)
    once = len(count)                                     # 2 toggles (old off, new on) -> 2 signals
    for _ in range(3):
        row.set_candidates(cands)
    count.clear()
    row.thumbs[0].setChecked(True)
    assert len(count) == once                             # idToggled is connected once, not once per call


def test_tag_suggestion_box_rebuilds_show_each_line_once(qtbot):
    t = SimpleNamespace(display_title="Song", path="C:/x/song.mp3", artist="")
    s = Suggestion(t, {"album": ("", "Alb", "file"), "artist": ("", "Art", "file")})
    row = _SongRow(s)
    qtbot.addWidget(row)
    row.show()
    row.set_suggestion(Suggestion(t, {}))
    row.set_suggestion(Suggestion(t, {}))
    assert visible_labels(row, "No suggestion yet.") == 1
    row.set_suggestion(s)
    row.set_suggestion(s)
    assert visible_labels(row, "No suggestion yet.") == 0
    assert len(row.checks) == 2 and visible_labels(row, "Song") == 1


def test_write_tags_panel_rebuilds_show_each_row_once(qtbot):
    p = WriteTagsPanel()
    qtbot.addWidget(p)
    p.resize(640, 600)
    p.show()
    t = SimpleNamespace(display_title="Only Song", artist="Someone")
    items = [(t, {"title": ("a", "b")})]
    for _ in range(2):
        p.set_preview(items)
    assert len(p.rows) == 1
    assert visible_labels(p, "Only Song  —  Someone") == 1
    p.set_preview([])
    p.set_preview([])
    assert visible_labels(p, "Every file already has the tags moum player shows.") == 1
    assert visible_labels(p, "Only Song  —  Someone") == 0


def test_toast_action_buttons_do_not_double_up(qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    host.resize(900, 600)
    host.show()
    toast = Toast(host)
    acts = [("Undo", lambda: None, True), ("Skip", lambda: None, False)]
    toast.show_message("Hello", 0, acts)
    toast.show_message("Hello", 0, acts)                  # no event loop between
    assert visible_of_type(toast, type(toast.buttons[0])) == 2
    toast.show_message("Hello", 0, ())
    assert visible_of_type(toast, type(toast.dot)) == 1 and toast.buttons == []
