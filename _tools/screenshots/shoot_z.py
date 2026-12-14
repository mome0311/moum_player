"""Screenshots of user-defined purchase sources: Settings > Library > Purchase sources (en + ja), Edit properties
with a custom source chip and the "+ Add..." row, the sidebar with custom sources. Offscreen, dark theme.
Safety: works on COPIES of _dev/sandbox (_dev/sandbox/z_run); never %APPDATA%, never the real library.
Output: _dev/screens/Z_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_z.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "z_run"
OUT = REPO / "_dev" / "screens"
shutil.rmtree(RUN, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
OUT.mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(RUN / "player_data")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(RUN / "deck_data")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "library" / "Music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src")]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from moum_player import paths  # noqa: E402
from moum_player.audio.devices import DeviceInfo  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN))
app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)

s = Settings()
s.set("theme", "dark")
s.set("language", "en")
s.set("resume", False)
s.save()
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1440, 900)
win.show()


def settle():
    for _ in range(6):
        app.processEvents()


def save(img, name):
    settle()
    img.save(str(OUT / f"Z_{name}.png"))
    print("saved", name)


settle()
tracks = list(win.cache.tracks)
juno, boom, ban = win.add_source("Juno Download"), win.add_source("Boomkat"), win.add_source("Bandcamp Friday")
# a few songs per source (through the real edit path)
for i, t in enumerate(tracks[:12]):
    win.edit_track(t)
    p = win.overlay.panel
    p.chips[(juno, boom, "bandcamp", "cd")[i % 4]].click()
    p.save_btn.click()
    settle()
win.set_source_hidden("beatport", True)
win.set_view("songs")
settle()
save(win.grab(), "01_sidebar_custom_sources")

for lang, tag in (("en", "en"), ("ja", "ja")):
    win.set_language(lang)
    settle()
    win.open_settings("sources")
    settle()
    sw = win._settings_win
    sw.resize(980, 900)
    settle()
    win.open_settings("sources")
    settle()
    save(sw.grab(), f"02_settings_sources_{tag}")
    win.close_settings_window()

win.set_language("en")
settle()
win.set_source_hidden("beatport", False)
win.edit_track(tracks[0])
p = win.overlay.panel
p.add_chip.click()
p.add_edit.setText("Qobuz")
settle()
save(win.grab(), "03_edit_add_row_en")
p.add_source_now()
settle()
save(win.grab(), "04_edit_custom_chip_en")
win.set_language("ja")
win.close_overlay()
win.edit_track(tracks[0])
p = win.overlay.panel
p.add_chip.click()
settle()
save(win.grab(), "05_edit_add_row_ja")
print("done")
os._exit(0)
