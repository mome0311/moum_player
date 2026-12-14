"""Screenshots of the Settings window (task L): every tab in the dark theme, one in the light theme, at the
offscreen screen's device pixel ratio 1.25 (a stand-in for Windows' 125 %) and with display size 125 %.

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR point into a fresh temp folder (never %APPDATA%); the
deck DB is synthetic; NullOutput; no network. Output: _dev/screens/L_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_l.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "_dev" / "screens"
DPR = "1.25"

work = Path(tempfile.mkdtemp(prefix="Lshoot_"))
player_dir, deck_dir, music = work / "player", work / "deck", work / "music"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
(work / "screen.json").write_text('{"screens": [{"name": "s", "x": 0, "y": 0, "width": 3200, "height": 2000, '
                                  '"logicalDpi": 96, "logicalBaseDpi": 96, "dpr": %s}]}' % DPR, encoding="utf-8")
os.chdir(work)
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=screen.json"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import mockdata  # noqa: E402
from moum_player import paths  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from moum_player.ui.settings_panel import SECTIONS  # noqa: E402
from synth import make_deck_db  # noqa: E402

assert str(paths.settings_path()).startswith(str(player_dir))
app = QApplication([])
theme.load_fonts()
for _f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc"):
    if Path("C:/Windows/Fonts/" + _f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + _f)
OUT.mkdir(parents=True, exist_ok=True)
make_deck_db(paths.default_deck_db_path(), mockdata.tracks(str(music).replace("\\", "/")), mockdata.PLAYLISTS)


def shoot(th: str, tabs, tag: str, zoom: int = 100) -> None:
    s = Settings()
    s.set("theme", th)
    s.set("language", "en")
    s.set("display_scale", zoom)
    s.set("resume", False)
    s.save()
    i18n.set_language("en")
    theme.apply(th)
    win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                     device_lister=lambda: [])
    win.resize(1440, 900)
    win.show()
    app.processEvents()
    for key in tabs:
        win.open_settings(key)
        for _ in range(3):
            app.processEvents()
        out = OUT / f"L_{th}_{key}{tag}.png"
        win._settings_win.grab().save(str(out))
        print(out, win._settings_win.size())
    win.close()


shoot("dark", [k for k, _l in SECTIONS], "")
shoot("light", ["general", "library"], "")
shoot("dark", ["general", "library", "advanced"], "_zoom125", 125)
