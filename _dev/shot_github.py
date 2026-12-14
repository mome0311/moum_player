r"""Settings › Online with the "Open GitHub" row (sandbox only).
Run:  venv\Scripts\python.exe _dev\shot_github.py   ->  _dev/screens/GH_online_ja.png"""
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import FakeAutostartBackend, register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.platform import autostart  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")
fake = FakeAutostartBackend()
autostart.default_backend = lambda: fake
tmp = ROOT / "_dev" / "sandbox_gh_settings.json"
tmp.unlink(missing_ok=True)
s = Settings(tmp)
for k, v in (("theme", "light"), ("language", "ja"), ("show_splash", False)):
    s.set(k, v)
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
win.resize(1920, 1080)
win.show()
app.processEvents()
win.open_settings("online")
sw = win._settings_win
sw.show()
p = win.settings_panel()
row = p.controls["Open GitHub"].parentWidget()
while row is not None and type(row).__name__ != "Row":
    row = row.parentWidget()
p.scrolls["online"].verticalScrollBar().setValue(max(0, row.y() - 120))
for _ in range(3):
    app.processEvents()
    time.sleep(0.1)
sw.grab().save(str(OUT / "GH_online_ja.png"))
win.close_settings_window()
tmp.unlink(missing_ok=True)
win.quit_app()
