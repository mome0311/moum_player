"""Screenshots for task S (brand assets): splash in both themes, main window dark + light, mini player.

Safety: MOUM_PLAYER_APP_DATA_DIR / MOUM_DECK_APP_DATA_DIR point into a fresh temp folder (never %APPDATA%); the
deck DB is synthetic; NullOutput; no network. Output: _dev/screens/S_*.png

    venv\\Scripts\\python _tools\\screenshots\\shoot_s.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
OUT = REPO / "_dev" / "screens"

work = Path(tempfile.mkdtemp(prefix="Sshoot_"))
player_dir, deck_dir, music = work / "player", work / "deck", work / "music"
for d in (player_dir, deck_dir, music):
    d.mkdir()
appdata = os.environ.get("APPDATA", "").lower()
assert not appdata or appdata not in str(work).lower(), "the temp folder must not be under %APPDATA%"
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(player_dir)
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(deck_dir)
os.chdir(work)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests"), str(HERE)]

from PySide6.QtGui import QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import mockdata  # noqa: E402
from moum_player import paths  # noqa: E402
from moum_player.audio.engine import PlayerEngine  # noqa: E402
from moum_player.audio.output import NullOutput  # noqa: E402
from moum_player.library import models as lm  # noqa: E402
from moum_player.settings import Settings  # noqa: E402
from moum_player.ui import i18n, icons, theme  # noqa: E402
from moum_player.ui.main_window import MainWindow  # noqa: E402
from moum_player.ui.splash import Splash  # noqa: E402
from synth import make_deck_db  # noqa: E402

assert str(paths.settings_path()).startswith(str(player_dir))
app = QApplication([])
theme.load_fonts()
for _f in ("YuGothR.ttc", "YuGothM.ttc", "YuGothB.ttc"):
    if Path("C:/Windows/Fonts/" + _f).exists():
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + _f)
OUT.mkdir(parents=True, exist_ok=True)
make_deck_db(paths.default_deck_db_path(), mockdata.tracks(str(music).replace("\\", "/")), mockdata.PLAYLISTS)
i18n.set_language("en")

for th in ("dark", "light"):
    theme.apply(th)
    sp = Splash()
    sp.show()
    sp.step("Reading moum deck database", 0.62, lm.OK)
    app.processEvents()
    sp.panel_image().save(str(OUT / f"S_splash_{th}.png"))
    sp.close()

for th in ("dark", "light"):
    s = Settings()
    s.set("theme", th)
    s.set("language", "en")
    s.set("resume", False)
    s.save()
    theme.apply(th)
    win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(4000), threaded=False),
                     device_lister=lambda: [])
    win.resize(1440, 900)
    win.show()
    for _ in range(3):
        app.processEvents()
    win.grab().save(str(OUT / f"S_main_{th}.png"))
    sb = win.sidebar.grab()
    sb.save(str(OUT / f"S_sidebar_{th}.png"))
    win.toggle_mini()
    for _ in range(3):
        app.processEvents()
    win.mini.grab().save(str(OUT / f"S_mini_{th}.png"))
    win.close()
print("done", OUT)
