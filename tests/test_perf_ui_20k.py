"""UI speed with a 20,000-track synthetic library (offscreen, tmp DB): building the window, scrolling
the song list with real repaints, switching views, typing a search, sorting by a column, and the
display-size rebuild. Timings are printed (run with -s) and asserted against generous limits, so a
slow machine does not flake while a real regression (e.g. per-row widgets, full-model repaints,
synchronous artwork reads) still fails."""
import time

import pytest
from PySide6.QtWidgets import QApplication

from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui.main_window import MainWindow
from synth import make_deck_db, random_tracks

N = 20_000


@pytest.fixture
def big_window(qtbot, deck_db_path):
    make_deck_db(deck_db_path, random_tracks(N), [("Big", list(range(1, 5001)))])
    t = time.perf_counter()
    win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    win.setMinimumSize(0, 0)
    win.resize(1440, 900)
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    win._t_build = time.perf_counter() - t
    return win


def timed(fn) -> float:
    t = time.perf_counter()
    fn()
    QApplication.processEvents()
    return time.perf_counter() - t


def test_ui_20k_scroll_switch_search_sort(big_window):
    win = big_window
    v = win.songs_pane
    assert v.tmodel.rowCount() == N
    sb = v.verticalScrollBar()

    def scroll():
        for i in range(50):
            sb.setValue(int(sb.maximum() * i / 49))
            v.viewport().repaint()

    t_scroll = timed(scroll)
    t_views = {}
    for name in ("albums", "artists", "playlists", "songs"):
        t_views[name] = timed(lambda n=name: (win.set_view(n), win.repaint()))
    t_grid_scroll = 0.0
    win.set_view("albums")
    gsb = win.grid.verticalScrollBar()

    def gscroll():
        for i in range(30):
            gsb.setValue(int(gsb.maximum() * i / 29))
            win.grid.viewport().repaint()

    t_grid_scroll = timed(gscroll)
    win.set_view("songs")

    def type_search():
        for q in ("b", "bl", "blu", "blue", "blue n"):
            win.search.setText(q)
            win._search_timer.stop()
            win.refresh()
            v.viewport().repaint()

    t_search = timed(type_search)
    win.search.setText("")
    win.refresh()
    t_sort = timed(lambda: (win.page.songs.header.click_column("time"), v.viewport().repaint()))
    t_album = timed(lambda: (win.open_album(win.cache.albums()[0].tracks[0].album.casefold().strip()), win.repaint()))
    t_zoom = timed(lambda: (win.set_zoom(125), win.repaint()))
    win.set_zoom(100)
    print(f"\n[UI 20k] build={win._t_build*1000:.0f}ms scroll50={t_scroll*1000:.0f}ms "
          f"views={ {k: round(x * 1000) for k, x in t_views.items()} }ms grid-scroll30={t_grid_scroll*1000:.0f}ms "
          f"search5={t_search*1000:.0f}ms sort={t_sort*1000:.0f}ms album={t_album*1000:.0f}ms "
          f"zoom-rebuild={t_zoom*1000:.0f}ms")
    assert win._t_build < 8.0
    # the player's own library on top (U2): an edit, a removal, the SOURCES filter, a reload with
    # 20,000 player.db rows applied
    win.set_view("songs")
    t0 = win.songs_pane.tmodel.tracks[0]
    win.edit_track(t0)
    win.overlay.panel.chips["cd"].click()
    t_edit = timed(lambda: (win.overlay.panel.save_btn.click(), win.repaint()))
    t_remove = timed(lambda: (win.remove_from_library([win.songs_pane.tmodel.tracks[1]]), win.repaint()))
    t_source = timed(lambda: (win.open_source("cd"), win.repaint()))
    from moum_player.library.player_db import Override
    rows = [Override(path=t.path, source="bandcamp") for t in win._deck_tracks]
    win.pdb.save_overrides(rows)
    win._ov = win.pdb.load_overrides()
    t_reload = timed(lambda: (win.load_library(force=True), win.repaint()))
    print(f"[UI 20k player.db] edit={t_edit*1000:.0f}ms remove={t_remove*1000:.0f}ms source={t_source*1000:.0f}ms "
          f"reload-with-20k-rows={t_reload*1000:.0f}ms")
    assert win.sidebar.src_rows["bandcamp"].count == f"{N:,}"      # (these rows also un-remove the one)
    assert t_edit < 1.5 and t_remove < 1.5 and t_source < 1.0 and t_reload < 4.0
    assert t_scroll < 2.5                       # 50 full repaints of a 15-row viewport
    assert max(t_views.values()) < 1.5
    assert t_grid_scroll < 3.0
    assert t_search < 1.5
    assert t_sort < 1.5
    assert t_album < 1.0
    assert t_zoom < 3.0
