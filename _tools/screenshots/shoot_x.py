"""Screenshots of the draggable panel borders (default / widened sidebar + narrow queue / handle hover), dark and light, in a COPY of _dev/sandbox.
Safety: _dev/sandbox/x_run copies only; never %APPDATA%, never the real library.  Output: _dev/screens/X_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_x.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "x_run"
OUT = REPO / "_dev" / "screens"
shutil.rmtree(RUN, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
shutil.copytree(SB / "library", RUN / "library")
OUT.mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(RUN / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(RUN / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(RUN / "library" / "Music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library.cache import album_key  # noqa: E402
from moum_player.library.player_db import Override  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN)) and str(paths.deck_app_data_dir()).startswith(str(RUN))
app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
s = Settings()
s.set("theme", "dark")
s.set("sidebar_width", 232)
s.set("queue_width", 320)
s.set("language", "en")
s.set("resume", False)
s.save()
i18n.set_language("en")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1440, 900)
win.show()


def settle():
    for _ in range(4):
        app.processEvents()


settle()
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def drag(h, dx):
    g0 = h.mapToGlobal(h.rect().center())
    QTest.mousePress(h, Qt.MouseButton.LeftButton, pos=h.rect().center())
    for i in (1, 2, 3):
        QTest.mouseMove(h, h.mapFromGlobal(QPoint(g0.x() + round(dx * i / 3), g0.y())))
        settle()
    QTest.mouseRelease(h, Qt.MouseButton.LeftButton, pos=h.mapFromGlobal(QPoint(g0.x() + dx, g0.y())))
    settle()


for mode in ("dark", "light"):
    win.set_theme(mode)
    settle()
    win.settings.set("sidebar_width", 232)
    win.settings.set("queue_width", 320)
    win._fit_panels()
    win.set_view("songs")
    settle()
    win.grab().save(str(OUT / f"X_01_default_{mode}.png"))
    drag(win.handle_sidebar, 110)
    drag(win.handle_queue, 70)
    win.set_view("albums")
    settle()
    win.grab().save(str(OUT / f"X_02_wide_sidebar_narrow_queue_{mode}.png"))
    win.set_view("songs")
    settle()
    h = win.handle_sidebar
    h._hover = True
    h.update()
    settle()
    win.grab().save(str(OUT / f"X_03_handle_hover_{mode}.png"))
    h._hover = False
    h.update()
print("done")
win.close()
