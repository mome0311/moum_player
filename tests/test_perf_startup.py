"""Start-up work stays cheap as the library grows (synthetic 20,000-song deck DB + the player's own
songs and overrides, offscreen, tmp dirs). Thresholds are generous so a slow machine does not flake;
the call-count checks are exact and catch O(n) regressions that timing alone would hide."""
import time

from PySide6.QtWidgets import QApplication

from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.library import player_db
from moum_player.library.player_db import LibRow, Override
from moum_player.settings import Settings
from moum_player.ui.main_window import MainWindow
from synth import make_deck_db, random_tracks

N = 20_000


def _window(qtbot):
    win = MainWindow(Settings(), PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False),
                     device_lister=lambda: [])
    qtbot.addWidget(win)
    return win


def test_startup_20k_with_own_songs_and_overrides(qtbot, deck_db_path, monkeypatch):
    rows = random_tracks(N)
    make_deck_db(deck_db_path, rows, [("Big", list(range(1, 3001)))])
    pdb = player_db.PlayerDB()
    pdb.add_library([LibRow(path=f"C:/own/Own Album {j // 10}/{j % 10 + 1:02d} own {j}.flac", title=f"Own {j}",
                            artist="Own", album=f"Own Album {j // 10}", duration=200.0, file_format="flac",
                            added_at="2025-01-01T00:00:00", missing=True) for j in range(600)])
    pdb.save_overrides([Override(path=r["rel_path"], source="cd") for r in rows[::12]])
    pdb.close()

    t = time.perf_counter()
    win = _window(qtbot)
    t_init = time.perf_counter() - t
    assert len(win.cache.tracks) == N + 600
    t = time.perf_counter()
    win.show()
    qtbot.waitExposed(win)
    QApplication.processEvents()
    t_paint = time.perf_counter() - t
    print(f"\n[start-up 20k] MainWindow()={t_init*1000:.0f}ms show+first paint={t_paint*1000:.0f}ms")
    assert t_init < 8.0 and t_paint < 3.0

    # a quiet deck poll and a refresh without changes do no O(n) path work and no reload
    calls = []
    from moum_player.ui.mainwin import editing, library_load
    real = library_load.path_key
    for mod in (library_load, editing):
        monkeypatch.setattr(mod, "path_key", lambda p: (calls.append(p), real(p))[1])
    t = time.perf_counter()
    for _ in range(20):
        win.load_library()                       # nothing changed: returns at once
    assert (time.perf_counter() - t) < 1.0
    assert len(calls) == 0

    # the deck merge only normalises deck songs whose file name matches an own song's (here: none)
    calls.clear()
    win._deck_tracks = win._merged_tracks()
    assert len(calls) < 2 * 600 + 50
