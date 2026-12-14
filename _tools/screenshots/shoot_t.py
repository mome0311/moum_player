"""Screenshots of the album artist display (task T): a Bangarang-like album in a COPY of _dev/sandbox.
Safety: _dev/sandbox/t_run copies only; never %APPDATA%, never the real library.  Output: _dev/screens/T_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_t.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SB = REPO / "_dev" / "sandbox"
RUN = SB / "t_run"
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
tr = [t for t in win.cache.tracks if not t.own]
names = ["Skrillex", "Skrillex feat. Sirah", "Skrillex & The Doors", "Skrillex & Wolfgang Gartner",
         "Skrillex, 12th Planet & Kill the Noise", "Skrillex feat. Ellie Goulding"]
n = min(len(names), max(0, len(tr) - 2))
ovs = [Override(path=str(t.path), artist=a, album="Bangarang", album_artist="") for t, a in zip(tr, names[:n])]
win.pdb.save_overrides(ovs)
win._ov = win.pdb.load_overrides()
win._apply_library()
win.view, win.filter = "albums", None
win.refresh()
settle()
win.grab().save(str(OUT / "T_01_album_grid.png"))
a = win.cache.albums()
bang = next(x for x in a if x.name == "Bangarang")
print("Bangarang tracks", len(bang.tracks), "artist ->", bang.artist)
win.open_album(album_key(bang.tracks[0]))
settle()
win.grab().save(str(OUT / "T_02_album_detail.png"))
win.close()
print("done")
