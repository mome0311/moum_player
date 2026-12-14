"""No control is drawn over another or sticks out of its row: main views, the play bar, every Settings
section, Edit properties, Export and the mini player, at several window sizes and display sizes
(from the window's minimum size up). Overlays are checked on their own (they cover the window)."""
import itertools
import pytest
from PySide6.QtCore import QRect, QPoint
from PySide6.QtWidgets import QApplication, QWidget, QAbstractButton, QAbstractScrollArea
from moum_player.ui import theme
from moum_player.ui.theme import px
from moum_player.ui.widgets import Segmented, SearchBox, Slider, Chip, Toggle
from moum_player.ui.settings_panel import SECTIONS
from test_ui_sources import _lib, _with_source
from test_p2_ui import build

KINDS = (QAbstractButton, Segmented, SearchBox, Slider, Chip, Toggle)

def name(w):
    t = w.text() if hasattr(w, "text") and callable(w.text) else ""
    return t or w.accessibleName() or w.toolTip()[:20] or type(w).__name__

def scan(root, label, out, scrolled_ok=True):
    ws = [w for w in root.findChildren(QWidget) if isinstance(w, KINDS) and w.isVisibleTo(root) and w.width() > 0]
    rects = []
    for w in ws:
        clip = None
        p = w.parentWidget()
        while p is not None and p is not root:
            if isinstance(p, QAbstractScrollArea):
                clip = p; break
            p = p.parentWidget()
        r = QRect(w.mapTo(root, QPoint(0, 0)), w.size())
        rects.append((w, r, clip))
        par = w.parentWidget()
        pr = QRect(par.mapTo(root, QPoint(0, 0)), par.size())
        if not pr.contains(r) and clip is None:
            out.add(f"{label}: '{name(w)}' sticks out of {type(par).__name__} by {r.right()-pr.right()},{r.bottom()-pr.bottom()}")
    for (a, ra, ca), (b, rb, cb) in itertools.combinations(rects, 2):
        if a.isAncestorOf(b) or b.isAncestorOf(a) or ca is not cb:
            continue
        i = ra.intersected(rb)
        if i.width() > 1 and i.height() > 1:
            out.add(f"{label}: '{name(a)}' x '{name(b)}' overlap {i.width()}x{i.height()}")

@pytest.mark.parametrize("lang", ["en", "ja"])
def test_overlaps(qtbot, tmp_path, deck_db_path, lang):
    """The same in Japanese (labels are wider / taller there): at display size 100 and 125 %."""
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    _with_source(win)
    win.set_language(lang)
    out = set()
    for zoom in ((90, 100, 125, 150) if lang == "en" else (100, 125)):
        win.set_zoom(zoom)
        for (w, h) in ((1100, 700), (1280, 800), (1440, 900), (1920, 1080)):
            w, h = max(w, px(1100)), max(h, px(700))
            win.resize(w, h); QApplication.processEvents()
            lab = f"z{zoom} {w}x{h}"
            for nm, go in (("songs", lambda: win.set_view("songs")), ("albums", lambda: win.set_view("albums")),
                           ("artists", lambda: win.set_view("artists")), ("playlists", lambda: win.set_view("playlists")),
                           ("source", lambda: win.open_source("bandcamp")),
                           ("source-albums", lambda: win.set_source_view("albums")),
                           ("artist", lambda: win.open_artist("A1")),
                           ("album", lambda: win.open_album(next(iter(win.cache._album_by_key))))):
                go(); QApplication.processEvents(); QApplication.processEvents()
                scan(win.centralWidget(), f"{lab} {nm}", out)
            win.set_source_view("songs"); win.set_view("songs")
            for key, _l in SECTIONS:
                win.open_settings(key); QApplication.processEvents(); QApplication.processEvents()
                scan(win._settings_win, f"{lab} settings/{key}", out)
            win.close_settings_window()
            win.edit_track(win.cache.tracks[0]); QApplication.processEvents(); QApplication.processEvents()
            scan(win.overlay, f"{lab} edit", out)
            win.close_overlay()
            win.open_export(); QApplication.processEvents(); QApplication.processEvents()
            scan(win.overlay, f"{lab} export", out)
            win.close_overlay()
        win.toggle_mini(); QApplication.processEvents(); QApplication.processEvents()
        if win.mini is not None:
            scan(win.mini, f"z{zoom} mini", out)
        win.toggle_mini(); QApplication.processEvents()
    assert not out, "\n".join(sorted(out))


def test_overlay_panel_keeps_its_rounded_corners(qtbot, tmp_path, deck_db_path):
    """The scroll area holding an overlay panel must not paint a square background over it."""
    _lib(tmp_path, deck_db_path)
    win = build(qtbot)
    for open_it in (lambda: win.edit_track(win.cache.tracks[0]),):
        open_it()
        QApplication.processEvents()
        ov = win.overlay
        r = ov.panel_rect()
        img = ov.grab().toImage()
        assert not ov.panel.autoFillBackground()
        assert img.pixelColor(r.x() + 1, r.y() + 1) != img.pixelColor(r.center().x(), r.y() + 40)
        win.close_overlay()
