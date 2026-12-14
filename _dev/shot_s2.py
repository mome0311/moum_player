r"""Phase 2 screenshots (Settings > Playback) (sandbox only: _dev/sandbox; settings in a throw-away file; fake registry + fake tray).
Run:  venv\Scripts\python.exe _dev\shot_s2.py   ->  _dev/screens/S2_*.png"""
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
from conftest import register_cjk_fonts  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.ui import main_window  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

OUT = ROOT / "_dev" / "screens"
app = QApplication.instance() or QApplication(sys.argv)
register_cjk_fonts()
theme.apply("light")

tmp_settings = ROOT / "_dev" / "sandbox_s2_settings.json"
tmp_settings.unlink(missing_ok=True)
s = Settings(tmp_settings)
s.set("theme", "light")
s.set("language", "ja")
s.set("show_splash", False)
s.set("crossfade_sec", 5)
s.set("volume_levelling", "album")
s.set("exclusive_mode", True)
s.set("output_device", {"name": "Speakers (Realtek High Definition Audio)", "hostapi": "MME"})
DEVS = [DeviceInfo(1, "Speakers (Realtek High Definition Audio)", "MME", 48000.0, 2),
        DeviceInfo(2, "Speakers (Realtek High Definition Audio)", "Windows WASAPI", 48000.0, 2)]
main_window.exclusive_available = lambda: True      # the picture shows the Windows look
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: list(DEVS))
win.set_language("ja")
win.resize(1920, 1080)
win.show()
app.processEvents()
time.sleep(0.3)
app.processEvents()


def shot(name, bottom=False):
    win.open_settings("playback")
    sw = win._settings_win
    sw.show()
    app.processEvents()
    if bottom:
        sb = win.settings_panel().scrolls["playback"].verticalScrollBar()
        sb.setValue(sb.maximum())
    time.sleep(0.2)
    app.processEvents()
    sw.grab().save(str(OUT / name))
    print(name, sw.width(), sw.height())
    win.close_settings_window()


shot("S2_playback_ja.png")
shot("S2_playback_bottom_ja.png", True)
win._exclusive_note = "failed: Device unavailable"
shot("S2_playback_fallback_ja.png")
win._exclusive_note = ""
win.device_lister = lambda: DEVS[:1]
shot("S2_playback_nowasapi_ja.png")
tracks = [t for t in win._deck_tracks if not t.missing][:3]
win._play_from(tracks, 0)
for _ in range(5):
    app.processEvents()
win.grab().save(str(OUT / "S2_main_1920_ja.png"))
tmp_settings.unlink(missing_ok=True)
win.quit_app()
