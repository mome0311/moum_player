"""Measure moum player's start-up and common actions on a SYNTHETIC perf sandbox (_dev/make_perf_sandbox.py).

    venv\\Scripts\\python.exe _dev\\perf_startup.py <N> [--cold] [--profile out.prof] [--json out.json]

Runs the same steps as main.py (splash included) offscreen, then: first paint, the deferred work that
follows in the first seconds (artwork, the BPM analysis scan), view switches, typing a search, a
deck change poll and a forced reload. --cold empties the artwork disk cache first. Prints a timing
table (ms). Never touches your real library or app data.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent


def main() -> None:
    args = sys.argv[1:]
    n = int(args[0])
    cold = "--cold" in args
    prof = args[args.index("--profile") + 1] if "--profile" in args else None
    out_json = args[args.index("--json") + 1] if "--json" in args else None
    base = ROOT / "perf_sandbox" / f"n{n}"
    if not base.is_dir():
        raise SystemExit(f"run _dev/make_perf_sandbox.py {n} first")
    os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(base / "player_data")
    os.environ["MOUM_DECK_APP_DATA_DIR"] = str(base / "deck_data")
    os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(base / "music")
    if "--real" not in args:                   # --real: the native Windows platform (a window shows)
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(PROJECT / "src"))
    if cold:
        shutil.rmtree(base / "player_data" / "artwork_cache", ignore_errors=True)

    marks: list[tuple[str, float]] = []
    t0 = time.perf_counter()

    def mark(name: str) -> None:
        marks.append((name, (time.perf_counter() - t0) * 1000))

    profiler = None
    if prof:
        import cProfile

        profiler = cProfile.Profile()
        profiler.enable()

    # ---- main.py, step by step ----  (--seq old: the order before the start-up work; default: main.py's now)
    old = "--seq" in args and args[args.index("--seq") + 1] == "old"
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QApplication

    from moum_player.ui import i18n, icons, theme
    if "--real" in args and not old:
        plat = theme.platform_default()
        if plat:
            os.environ["QT_QPA_PLATFORM"] = plat
    if old:
        from moum_player.audio.engine import PlayerEngine
        from moum_player.audio.output import NullOutput
        from moum_player.settings import Settings
        from moum_player.ui.main_window import MainWindow
    mark("imports")
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(icons.app_icon())
    theme.load_fonts()
    from moum_player.settings import Settings
    settings = Settings()
    i18n.set_language(settings.get("language") or "ja")
    theme.apply(settings.get("theme"))
    theme.set_zoom(settings.get("display_scale"))
    kept = None
    if not old:
        from moum_player.ui.splash import CachedSplash
        kept = CachedSplash.show_if_kept()
        mark("kept splash picture shown" if kept is not None else "(no kept splash picture)")
    if old:
        theme.install(app)
    mark("app+fonts+theme")
    if not old:
        from moum_player.audio.engine import PlayerEngine
        mark("  import engine")
        from moum_player.audio.output import NullOutput
        from moum_player.library import deck_reader
        from moum_player.paths import default_deck_db_path
        mark("  import deck_reader")
        import moum_player.ui.widgets  # noqa: F401
        mark("  import widgets")
        from moum_player.ui.main_window import MainWindow
        mark("imports (rest)")
        deck_reader.prefetch(settings.get("deck_db_path") or default_deck_db_path())
        mark("deck prefetch")
        theme.install(app)
        mark("theme.install (waits for the fonts)")
    from moum_player.ui.splash import Splash

    splash = Splash()
    splash.show()
    app.processEvents()
    steps: list[tuple[str, float]] = []

    def step(text, frac, db_state=None):
        steps.append((text, (time.perf_counter() - t0) * 1000))
        splash.step(text, frac, db_state)

    step("Opening library", 0.02)
    if kept is not None:
        kept.close()
    if not old:
        splash.save_cache()
    mark("splash shown")
    engine = PlayerEngine(output_factory=lambda: NullOutput(8000))
    win = MainWindow(settings, engine, device_lister=lambda: [], startup=step)
    mark("MainWindow()")
    win.resize(1440, 900)
    if "--split" in args:                      # prime_artwork, step by step
        root = win.centralWidget()
        root.resize(win.size())
        root.layout().activate()
        mark("  layout")
        root.grab()
        mark("  first grab")
        from moum_player.ui.artwork_cache import artwork_cache as _ac
        _ac().wait_idle(1.0)
        mark("  covers wait")
    elif hasattr(win, "prime_artwork"):
        win.prime_artwork(1.0)
    mark("prime_artwork")
    step("Ready", 1.0)

    painted = []

    class Spy(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Type.Paint and not painted:
                painted.append(time.perf_counter())
            return False

    spy = Spy()
    win.installEventFilter(spy)
    win.show()
    splash.finish()
    end = time.perf_counter() + 5
    while not painted and time.perf_counter() < end:
        app.processEvents()
    marks.append(("FIRST PAINT", (painted[0] - t0) * 1000 if painted else -1))
    first_paint = marks[-1][1]

    # ---- what follows right after start-up (idle seconds) ----
    t = time.perf_counter()
    end = t + 1.5
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.005)
    from moum_player.ui.artwork_cache import artwork_cache

    ta = time.perf_counter()
    artwork_cache().wait_idle(10)
    mark("artwork idle")

    def timed(label, fn):
        s = time.perf_counter()
        fn()
        app.processEvents()
        acts.append((label, (time.perf_counter() - s) * 1000))

    acts: list[tuple[str, float]] = []
    if hasattr(win, "_auto_analyze"):
        timed("auto-analyze scan (5 s timer)", win._auto_analyze)
        job = getattr(win, "_bpm_job", None)
        if job is not None and hasattr(job, "cancel"):
            job.cancel.set()
    timed("tick (deck poll, 100 ms timer) x10", lambda: [win.tick() for _ in range(10)])
    for v in ("albums", "artists", "playlists", "songs"):
        timed(f"view {v}", lambda v=v: (win.set_view(v), win.repaint()))
    timed("view albums (again)", lambda: (win.set_view("albums"), win.repaint()))
    timed("view songs (again)", lambda: (win.set_view("songs"), win.repaint()))

    def search():
        for q in ("y", "yu", "夢", "blue n", "blue ni", ""):
            win.search.setText(q)
            win._search_timer.stop()
            win.refresh()
            win.songs_pane.viewport().repaint()
    timed("search: 6 keystrokes", search)
    timed("sort by time", lambda: (win._header_sort("duration", False), win.songs_pane.viewport().repaint()))
    timed("open source page", lambda: (win.open_source("bandcamp"), win.repaint()))
    timed("back to songs", lambda: (win.set_view("songs"), win.repaint()))
    timed("reload (deck changed)", lambda: (win.load_library(force=True), win.repaint()))

    if profiler is not None:
        profiler.disable()
        profiler.dump_stats(prof)

    rows = [("--- start-up (ms since start) ---", None)] + marks + [("--- splash steps ---", None)] + steps \
        + [("--- actions (ms each) ---", None)] + acts
    print(f"\n== n={n:,} {'cold' if cold else 'warm'} | songs shown: {len(win.cache.tracks):,} ==")
    for k, v in rows:
        print(f"  {k:<42}" + ("" if v is None else f"{v:9.0f}"))
    if out_json:
        Path(out_json).write_text(json.dumps({"n": n, "cold": cold, "first_paint": first_paint,
                                              "marks": marks, "steps": steps, "acts": acts}, ensure_ascii=False),
                                  encoding="utf-8")
    sys.stdout.flush()
    win.close()
    artwork_cache().shutdown()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
