"""Entry point: python -m moum_player.main"""
from __future__ import annotations

import logging
import sys


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    from PySide6.QtWidgets import QApplication

    from . import APP_NAME, APP_USER_MODEL_ID
    from .audio.engine import PlayerEngine
    from .audio.output import SoundDeviceOutput
    from .platform.appid import set_app_user_model_id
    from .platform.mediakeys import MediaKeys
    from .settings import Settings
    from .ui import i18n, icons, theme
    from .ui.main_window import MainWindow

    set_app_user_model_id(APP_USER_MODEL_ID)
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(icons.app_icon())
    theme.load_fonts()

    settings = Settings()
    lang = settings.get("language") or i18n.system_language()
    i18n.set_language(lang)
    theme.apply(settings.get("theme"))
    theme.set_zoom(settings.get("display_scale"))
    theme.install(app)

    splash = None
    if settings.get("show_splash"):                     # Settings › General › Show splash screen
        from .ui.splash import Splash

        splash = Splash()
        splash.center_on_screen()
        splash.show()
        splash.step("Opening library", 0.02)
    engine = PlayerEngine(output_factory=SoundDeviceOutput)
    keys = MediaKeys(lambda action: {
        "toggle": engine.toggle, "next": engine.next, "previous": engine.previous, "stop": engine.stop,
    }[action]())
    win = MainWindow(settings, engine, media_keys=keys, startup=splash.step if splash is not None else None)
    logging.getLogger(__name__).info("media keys: %s", keys.start())
    if splash is not None:
        win.prime_artwork(1.0)                          # "Loading artwork": the covers of the first screen
        splash.step("Ready", 1.0)
    win.show()
    if splash is not None:
        splash.finish()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
