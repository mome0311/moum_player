"""Entry point: python -m moum_player.main"""
from __future__ import annotations

import logging
import sys


def main(argv: list[str] | None = None) -> int:
    from . import startup_log

    startup_log.reset()                                 # the clock of the start-up log starts here
    if sys.stderr is None or sys.stdout is None:        # started with pythonw (Open at sign-in): no console
        import os as _os

        sink = open(_os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    import os

    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, APP_USER_MODEL_ID, win_taskbar
    from .platform.appid import set_app_user_model_id
    from .platform.autostart import started_minimized
    from .settings import Settings
    from .ui import i18n, icons, theme

    startup_log.mark("imports_core")

    # Start-up order (see ui/theme.py, "start-up: the system font list"): a kept picture of the splash
    # shows first (no text, so no font list needed); then the rest of the app is imported and moum deck's
    # database read; the stylesheet / real splash load the fonts (seconds on a PC with many fonts).
    plat = theme.platform_default()
    if plat:
        os.environ["QT_QPA_PLATFORM"] = plat
    theme.no_ghosting()
    set_app_user_model_id(APP_USER_MODEL_ID)
    app = QApplication(argv if argv is not None else sys.argv)
    startup_log.mark("qapp_created")
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(icons.app_icon())
    theme.load_fonts()
    startup_log.mark("fonts_loaded")
    settings = Settings()
    from .library import skip_folders
    skip_folders.configure(settings.get("skip_folder_names"))
    startup_log.mark("settings_loaded")
    lang = settings.get("language") or i18n.system_language()
    i18n.set_language(lang)
    i18n.apply_qt_translator()
    theme.apply(settings.get("theme"))
    theme.set_zoom(settings.get("display_scale"))
    minimized = started_minimized(argv if argv is not None else sys.argv[1:])   # Open at sign-in: no splash, no window
    kept = None
    if settings.get("show_splash") and not minimized:
        from .ui.splash import CachedSplash

        kept = CachedSplash.show_if_kept()
    startup_log.mark("kept_splash_shown")

    from .audio.engine import PlayerEngine
    from .audio.output import SoundDeviceOutput
    from .library import deck_reader
    from .paths import default_deck_db_path
    from .platform.mediakeys import MediaKeys
    from .ui.main_window import MainWindow

    startup_log.mark("imports_app")
    try:                                               # read now, while the fonts load (used if unchanged)
        deck_reader.prefetch(settings.get("deck_db_path") or default_deck_db_path())
    except Exception:  # noqa: BLE001 - the window reads it again
        logging.getLogger(__name__).debug("deck prefetch failed", exc_info=True)
    startup_log.mark("deck_prefetched")
    # the stylesheet re-polishes the shown widgets, which needs the fonts: only now (it waits for the warm-up)
    theme.install(app)
    startup_log.mark("theme_installed")

    splash = None
    if settings.get("show_splash") and not minimized:   # Settings › General › Show splash screen
        from .ui.splash import Splash

        splash = Splash()
        splash.center_on_screen()
        splash.show()
        splash.step(i18n.tr("Opening library"), 0.02)
        if kept is not None:
            kept.close()
            kept.deleteLater()
        splash.save_cache()
        startup_log.mark("splash_shown")
    engine = PlayerEngine(output_factory=SoundDeviceOutput)
    keys = MediaKeys(lambda action: {
        "toggle": engine.toggle, "next": engine.next, "previous": engine.previous, "stop": engine.stop,
    }[action]())
    startup_log.mark("engine_ready")
    startup_log.info(show_splash=bool(splash is not None))
    win = MainWindow(settings, engine, media_keys=keys, startup=splash.step if splash is not None else None)
    startup_log.mark("window_built")
    logging.getLogger(__name__).info("media keys: %s", keys.start())
    if splash is not None:
        win.prime_artwork(1.0)                          # "Loading artwork": the covers of the first screen
        splash.step(i18n.tr("Ready"), 1.0)
        startup_log.mark("artwork_primed")
    if minimized:                                       # started at sign-in with "start minimized"
        if not win.start_in_tray():                     # no tray: a minimized window in the taskbar
            from PySide6.QtCore import Qt

            win.setWindowState(Qt.WindowState.WindowMinimized | (Qt.WindowState.WindowMaximized
                               if settings.get("start_maximized") else Qt.WindowState.WindowNoState))
            win.show()
    elif settings.get("start_maximized"):
        win.showMaximized()                             # fill the screen (the work area: the taskbar stays visible)
    else:
        win.show()
    win_taskbar.apply_to_window(win)                    # jump list: "moum player" + our icon, not "Python"
    if splash is not None:
        splash.finish()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
