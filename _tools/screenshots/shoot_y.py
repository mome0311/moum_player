"""Screenshots of the full Japanese UI (task Y): songs list, album page, Settings tabs, export panel, edit
dialog. Dark theme, Japanese, offscreen. Safety: works on COPIES of _dev/sandbox (_dev/sandbox/y_run);
never %APPDATA%, never the real library. Output: _dev/screens/Y_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_y.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "y_run"
OUT = REPO / "_dev" / "screens"
EXPORTS = SB / "exports"
for d in (RUN, EXPORTS):
    shutil.rmtree(d, ignore_errors=True)
shutil.copytree(SB / "deck_data", RUN / "deck_data")
shutil.copytree(SB / "player_data", RUN / "player_data", ignore=shutil.ignore_patterns("artwork_cache"))
OUT.mkdir(parents=True, exist_ok=True)
EXPORTS.mkdir(parents=True, exist_ok=True)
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
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402

assert str(paths.app_data_dir()).startswith(str(RUN))
app = QApplication([])
theme.load_fonts()
for f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc", "meiryo.ttc", "meiryob.ttc"):
    if Path("C:/Windows/Fonts/" + f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)

s = Settings()
s.set("theme", "dark")
s.set("language", "ja")
s.set("resume", False)
s.save()
i18n.set_language("ja")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                 device_lister=lambda: [DeviceInfo(0, "Speakers", "Windows WASAPI", 48000, 2)])
win.resize(1440, 900)
win.show()


def settle():
    for _ in range(4):
        app.processEvents()


def save(img, name):
    settle()
    img.save(str(OUT / f"Y_{name}.png"))
    print("saved", name)


settle()
win.set_view("songs")
settle()
save(win.grab(), "01_songs")
win.set_view("albums")
settle()
save(win.grab(), "02_albums")
key = next(iter(win.cache._album_by_key))
win.open_album(key)
settle()
save(win.grab(), "03_album_page")
win.set_view("songs")
for sec, nm in (("general", "04_settings_general"), ("library", "05_settings_library"), ("tags", "06_settings_tags"),
                ("advanced", "07_settings_advanced")):
    win.open_settings(sec)
    settle()
    save(win._settings_win.grab(), nm)
win.close_settings_window()

from moum_player.ui.export_ctx import build_context  # noqa: E402
from moum_player.ui.export_panel import ExportPanel  # noqa: E402

c = win.cache
SAMPLE = [{"id": "usb", "name": "MOUM_USB", "kind": "USB drive", "fs": "exFAT", "cap": 64, "free": 21.4,
           "last": "Not exported yet"},
          {"id": "folder", "name": i18n.tr("Choose folder…"), "kind": "Folder", "fs": "", "cap": 0, "free": 0,
           "last": "Any folder"}]
ctx = build_context(win)
p = ExportPanel(SAMPLE, len(c.tracks), sum(t.duration for t in c.tracks),
                [(q.name, len(c.playlist_tracks(q))) for q in win.playlists()], ctx=ctx)
p.closed.connect(win.close_overlay)
win._open_overlay(p, i18n.tr("Export library"), bg="GROUND")
settle()
win.overlay._place()
save(win.grab(), "08_export")
win.close_overlay()

win.edit_track([t for t in c.tracks if not t.own][0])
settle()
win.overlay._place()
save(win.grab(), "09_edit_properties")
win.close_overlay()

win.show_toast(i18n.tr("Nothing is playing"), 3000)
win._columns_menu()
settle()
save(win.grab(), "10_columns_menu")
