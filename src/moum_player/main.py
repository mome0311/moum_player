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
    app.setStyleSheet(theme.STYLESHEET)

    engine = PlayerEngine(output_factory=SoundDeviceOutput)
    holder: dict = {}
    keys = MediaKeys(lambda action: {
        "toggle": engine.toggle, "next": engine.next, "previous": engine.previous, "stop": engine.stop,
    }[action]())
    win = MainWindow(settings, engine, media_keys=keys)
    holder["status"] = keys.start()
    win.statusBar().showMessage(f"media keys: {holder['status']}", 5000)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
