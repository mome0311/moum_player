r"""_dev/screens/SK_import_skipped_ja.png: the import panel with the "skipped" line. Japanese, dark. Sandbox only
(_dev/sandbox_skipped): synthetic wav files, a sandbox deck database."""
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SB = ROOT / "_dev" / "sandbox_skipped"
shutil.rmtree(SB, ignore_errors=True)
for d in ("app", "deck", "music", "drop"):
    (SB / d).mkdir(parents=True, exist_ok=True)
os.environ["MOUM_PLAYER_APP_DATA_DIR"] = str(SB / "app")
os.environ["MOUM_DECK_APP_DATA_DIR"] = str(SB / "deck")
os.environ["MOUM_PLAYER_MUSIC_DIR"] = str(SB / "music")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
from PySide6.QtWidgets import QApplication

from conftest import register_cjk_fonts
from moum_player import paths
from moum_player.audio.engine import PlayerEngine
from moum_player.audio.output import NullOutput
from moum_player.settings import Settings
from moum_player.ui import theme
from moum_player.ui.main_window import MainWindow
from p2_helpers import make_song
from synth import make_deck_db

app = QApplication(sys.argv)
register_cjk_fonts()
OUT = ROOT / "_dev" / "screens"


def settle(n=15):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.03)


make_deck_db(paths.default_deck_db_path(), [])
drop = SB / "drop"
for i, t in enumerate(["Gold Hour", "Wake Me Slowly"], 1):
    make_song(drop / "Mira Solis" / "Gold Hour" / f"{i:02d} {t}.wav", t, "Mira Solis", "Gold Hour", track=i, value=0.1 + i / 50)
    make_song(drop / "Mira Solis" / "Gold Hour" / "_original" / f"{i:02d} {t}.wav", t, "Mira Solis", "Gold Hour", track=i, value=0.1 + i / 50)
make_song(drop / "Mira Solis" / "Gold Hour" / "_original" / "03 Higher.wav", "Higher", "Mira Solis", "Gold Hour", track=3, value=0.3)

s = Settings()
s.set("theme", "dark")
theme.apply("dark")
win = MainWindow(s, PlayerEngine(output_factory=lambda: NullOutput(8000), threaded=False), device_lister=lambda: [])
win.set_language("ja")
theme.apply("dark")
win.resize(1920, 1080)
win.show()
settle(60)
p = win.start_import([str(drop)])
p.wait()
for _ in range(100):
    settle(3)
    if p.step in ("review", "empty", "failed"):
        break
settle(30)
print("step", p.step, "|", p._skipped_text())
win.overlay.panel.grab().save(str(OUT / "SK_import_skipped_ja.png"))
sys.stdout.flush()
os._exit(0)
