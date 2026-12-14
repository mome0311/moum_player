r"""Phase 1 screenshots (sandbox only: _dev/sandbox; settings in a throw-away file; fake registry + fake tray).
Run:  venv\Scripts\python.exe _dev\shot_s1.py   ->  _dev/screens/S1_*.png"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SB = ROOT / "_dev" / "sandbox"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import moum_player  # noqa: E402
from conftest import FakeAutostartBackend, register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.platform import autostart  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme, tray  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from test_tray import FakeIcon  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")
fake = FakeAutostartBackend()
autostart.default_backend = lambda: fake            # never the real registry
tray.system_tray_available = lambda: True
tray.ICON_CLASS = FakeIcon

tmp_settings = ROOT / "_dev" / "sandbox_s1_settings.json"
tmp_settings.unlink(missing_ok=True)
s = Settings(tmp_settings)
s.set("theme", "light")
s.set("language", "ja")
s.set("show_splash", False)
s.set("close_action", "tray")
s.set("watch_folders", True)
s.set("check_updates", False)
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
win.watch._timer.stop()
fake.write(autostart.launch_args(True))             # "Open at sign-in" is on, minimized
win.resize(1920, 1080)
win.show()
app.processEvents()
time.sleep(0.3)
app.processEvents()


def shot(section, name, scroll_to=None):
    win.open_settings(section)
    sw = win._settings_win
    sw.show()
    app.processEvents()
    p = win.settings_panel()
    if scroll_to:
        row = p.controls[scroll_to].parentWidget()
        while row is not None and type(row).__name__ != "Row":
            row = row.parentWidget()
        sc = p.scrolls[section]
        sc.verticalScrollBar().setValue(max(0, row.y() - 20))
    app.processEvents()
    time.sleep(0.2)
    app.processEvents()
    sw.grab().save(str(OUT / name))
    print(name, sw.width(), sw.height())
    win.close_settings_window()


shot("general", "S1_general_ja.png", "Open at sign-in")
shot("library", "S1_library_ja.png", "Watch folders")
shot("online", "S1_online_ja.png", "Check for updates")
moum_player.UPDATE_REPO = "example/moum-player"       # only for this picture: the configured look
shot("online", "S1_online_configured_ja.png", "Check for updates")
moum_player.UPDATE_REPO = ""

tracks = [t for t in win._deck_tracks if not t.missing][:3]
win._play_from(tracks, 0)
for _ in range(5):
    app.processEvents()
m = win.tray.menu
win.tray.refresh_menu()
m.popup(QPoint(40, 40))
app.processEvents()
m.grab().save(str(OUT / "S1_tray_menu_ja.png"))
print("menu", m.width(), m.height())
m.hide()
win.grab().save(str(OUT / "S1_main_1920_ja.png"))
print("main", win.width(), win.height())
tmp_settings.unlink(missing_ok=True)
win.quit_app()
